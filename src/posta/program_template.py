"""Hazır program şablonları: bilinen bir stok programının tablo ve sütun adlarından, sihirbazın eşleme önerisini üretir.

Şablon yalnız bir **öneridir**: gerçek şemaya karşı uygulanır, bulunamayan tablo ve sütunlar atlanıp bildirilir, sorgu yine
sihirbazdan geçer (doğrulama, tırnaklama, salt okunur oturum, önizleme). Şablon SQL taşımaz; kod çalıştırmaz.

Her şablonun bir doğrulama durumu vardır: ``dogrulandi`` (hangi gerçek şemaya karşı denendiği yazılı) ya da
``dogrulanmadi`` (belge veya tahminden yazıldı; panelde uyarıyla gösterilir). Doğrulanmadı şablon sessizce "hazır" diye sunulmaz.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import yaml

from .sql_mapping import MappingError, build_products_joined, build_stock_joined

log = logging.getLogger("posta.program_template")

DIALECTS = ("postgres", "mysql", "mssql")
STATUSES = ("dogrulandi", "dogrulanmadi")
ID_RE = re.compile(r"^[a-z0-9_]{1,40}$")
MAX_FILE_BYTES = 64 * 1024


class TemplateError(ValueError):
    """Şablon dosyası geçersiz."""


@dataclass(frozen=True)
class ProgramTemplate:
    id: str
    name: str
    dialect: str
    status: str
    note: str            # kullanıcıya gösterilen açıklama
    verification: str    # doğrulandıysa: neye karşı denendi; doğrulanmadıysa: neye dayanıyor
    products: Mapping[str, object] | None   # {"table", "schema"?, "columns": {katalog_sütunu: kaynak_sütun}, "joins": [...]}
    stock: Mapping[str, object] | None      # {"table", "schema"?, "kod", "miktar", "rezerve"?, "joins": [...]}

    def public(self) -> dict[str, object]:
        return {"id": self.id, "name": self.name, "dialect": self.dialect, "status": self.status, "note": self.note, "verification": self.verification}


def _text(raw: Mapping[str, object], key: str, limit: int, required: bool = True) -> str:
    value = raw.get(key)
    if value is None or value == "":
        if required:
            raise TemplateError(f"'{key}' yazılmalı")
        return ""
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 and c not in "\n\t" for c in value):
        raise TemplateError(f"'{key}' geçersiz (metin olmalı, en çok {limit} karakter)")
    return value.strip()


def _names(value: object, what: str) -> dict[str, str]:
    if not isinstance(value, Mapping) or not value:
        raise TemplateError(f"{what} bir sözlük olmalı")
    out: dict[str, str] = {}
    for k, v in value.items():
        if not isinstance(k, str) or not isinstance(v, str) or not v.strip() or len(v) > 128:
            raise TemplateError(f"{what}: '{k}' geçersiz")
        out[k] = v.strip()
    return out


def _table_part(raw: object, what: str, fields: Sequence[str], optional: Sequence[str] = (), extra: Sequence[str] = ()) -> dict[str, object]:
    if not isinstance(raw, Mapping):
        raise TemplateError(f"'{what}' bir bölüm olmalı")
    unknown = set(raw) - {"tablo", "sema", *fields, *optional, *extra}
    if unknown:
        raise TemplateError(f"'{what}' içinde bilinmeyen alan: {', '.join(sorted(map(str, unknown)))}")
    table = raw.get("tablo")
    if not isinstance(table, str) or not table.strip() or len(table) > 128:
        raise TemplateError(f"'{what}.tablo' yazılmalı")
    out: dict[str, object] = {"table": table.strip()}
    if raw.get("sema") is not None:
        if not isinstance(raw["sema"], str) or not raw["sema"].strip() or len(raw["sema"]) > 128:
            raise TemplateError(f"'{what}.sema' geçersiz")
        out["schema"] = raw["sema"].strip()
    for field in (*fields, *optional):
        if field in raw and raw[field] is not None:
            if not isinstance(raw[field], str) or not raw[field].strip() or len(raw[field]) > 128:
                raise TemplateError(f"'{what}.{field}' geçersiz")
            out[field] = raw[field].strip()
        elif field in fields:
            raise TemplateError(f"'{what}.{field}' yazılmalı")
    return out


MAX_JOINS = 3
JOIN_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,19}$")


def _joins(raw: object, what: str) -> list[dict[str, object]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_JOINS:
        raise TemplateError(f"'{what}.birlestir' en çok {MAX_JOINS} birleştirme içeren bir liste olmalı")
    out: list[dict[str, object]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise TemplateError(f"'{what}.birlestir' öğesi bir sözlük olmalı")
        unknown = set(item) - {"ad", "tablo", "sema", "ana", "onun", "ic"}
        if unknown:
            raise TemplateError(f"'{what}.birlestir' içinde bilinmeyen alan: {', '.join(sorted(map(str, unknown)))}")
        name = item.get("ad")
        if not isinstance(name, str) or not JOIN_NAME_RE.match(name) or name in seen:
            raise TemplateError(f"'{what}.birlestir.ad' küçük harf/rakam/alt çizgiden oluşmalı ve tekrarlanmamalı")
        seen.add(name)
        entry: dict[str, object] = {"name": name, "inner": bool(item.get("ic", False))}
        for key, target in (("tablo", "table"), ("ana", "main"), ("onun", "other"), ("sema", "schema")):
            value = item.get(key)
            if value is None and key != "sema":
                raise TemplateError(f"'{what}.birlestir.{key}' yazılmalı")
            if value is not None:
                if not isinstance(value, str) or not value.strip() or len(value) > 128:
                    raise TemplateError(f"'{what}.birlestir.{key}' geçersiz")
                entry[target] = value.strip()
        out.append(entry)
    return out


def _check_refs(refs: Sequence[str], joins: Sequence[Mapping[str, object]], what: str) -> None:
    """'ad.sutun' başvurusundaki ad tanımlı bir birleştirme olmalı."""
    names = {str(j["name"]) for j in joins}
    for ref in refs:
        if "." in ref and ref.split(".", 1)[0] not in names:
            raise TemplateError(f"{what}: '{ref}' tanımsız bir birleştirmeye başvuruyor")


def parse_template(raw: object, file_id: str) -> ProgramTemplate:
    if not isinstance(raw, Mapping):
        raise TemplateError("dosya bir sözlük olmalı")
    unknown = set(raw) - {"id", "ad", "veritabani", "durum", "aciklama", "dogrulama", "urunler", "stok"}
    if unknown:
        raise TemplateError("bilinmeyen alan: " + ", ".join(sorted(map(str, unknown))))
    tid = _text(raw, "id", 40)
    if not ID_RE.match(tid) or tid != file_id:
        raise TemplateError("'id' küçük harf, rakam ve alt çizgiden oluşmalı ve dosya adıyla aynı olmalı")
    dialect = _text(raw, "veritabani", 20)
    if dialect not in DIALECTS:
        raise TemplateError(f"'veritabani' şunlardan biri olmalı: {', '.join(DIALECTS)}")
    status = _text(raw, "durum", 20)
    if status not in STATUSES:
        raise TemplateError(f"'durum' şunlardan biri olmalı: {', '.join(STATUSES)}")
    verification = _text(raw, "dogrulama", 400)  # iki durumda da zorunlu: ya neye karşı denendi, ya neye dayanıyor
    products = stock = None
    if raw.get("urunler") is not None:
        products = _table_part(raw["urunler"], "urunler", (), extra=("sutunlar", "birlestir"))
        products["columns"] = _names((raw["urunler"] or {}).get("sutunlar"), "urunler.sutunlar")
        products["joins"] = _joins((raw["urunler"] or {}).get("birlestir"), "urunler")
        if "kod" not in products["columns"]:  # type: ignore[operator]
            raise TemplateError("urunler.sutunlar içinde 'kod' eşlenmeli")
        _check_refs(list(products["columns"].values()), products["joins"], "urunler.sutunlar")  # type: ignore[union-attr,arg-type]
    if raw.get("stok") is not None:
        stock = _table_part(raw["stok"], "stok", ("kod", "miktar"), ("rezerve",), extra=("birlestir",))
        stock["joins"] = _joins(raw["stok"].get("birlestir"), "stok")
        _check_refs([str(stock[k]) for k in ("kod", "miktar", "rezerve") if stock.get(k)], stock["joins"], "stok")  # type: ignore[arg-type]
    if products is None and stock is None:
        raise TemplateError("'urunler' ya da 'stok' bölümünden en az biri olmalı")
    return ProgramTemplate(tid, _text(raw, "ad", 80), dialect, status, _text(raw, "aciklama", 600, required=False), verification, products, stock)


def load_template(path: Path) -> ProgramTemplate:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise TemplateError("dosya çok büyük")
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise TemplateError(f"okunamadı ({type(exc).__name__})") from None
    return parse_template(raw, path.stem)


def list_templates(directory: Path, dialect: str | None = None) -> list[ProgramTemplate]:
    """Klasördeki geçerli şablonlar (ada göre). Bozuk dosya atlanır ve günlüğe yazılır; panel çökmez."""
    out: list[ProgramTemplate] = []
    if directory.is_dir():
        for path in sorted(directory.glob("*.yaml")):
            try:
                template = load_template(path)
            except TemplateError as exc:
                log.warning("program şablonu atlandı: %s: %s", path.name, exc)
                continue
            if dialect is None or template.dialect == dialect:
                out.append(template)
    return out


def get_template(directory: Path, template_id: str) -> ProgramTemplate:
    if not ID_RE.match(template_id or ""):
        raise TemplateError("şablon bulunamadı")
    path = directory / f"{template_id}.yaml"
    if not path.is_file():
        raise TemplateError("şablon bulunamadı")
    return load_template(path)


def _find_table(tables: Sequence[Mapping[str, object]], part: Mapping[str, object]) -> Mapping[str, object] | None:
    want = str(part["table"]).lower()
    schema = str(part["schema"]).lower() if part.get("schema") else None
    for table in tables:
        if str(table["table"]).lower() == want and (schema is None or str(table.get("schema") or "").lower() == schema):
            return table
    return None


def _column(names: Sequence[str], wanted: str) -> str | None:
    """Şemadaki gerçek yazılışı döndürür (büyük/küçük harf farkı önemsiz)."""
    for name in names:
        if name == wanted:
            return name
    for name in names:
        if name.lower() == wanted.lower():
            return name
    return None


def _apply_simple(template: ProgramTemplate, tables: Sequence[Mapping[str, object]], catalog_columns: Sequence[str]) -> dict[str, object]:
    """Şablonu gerçek şemaya uygular. Döner: ``suggest`` (sihirbazla aynı biçim) ve ``missing`` (bulunamayanlar, kullanıcıya gösterilir)."""
    missing: list[str] = []
    products = stock = None
    if template.products:
        table = _find_table(tables, template.products)
        if table is None:
            missing.append(f"ürün tablosu: {template.products['table']}")
        else:
            names = [str(c["name"]) for c in table["columns"]]  # type: ignore[index]
            cols: dict[str, object] = {}
            for cat, source in template.products["columns"].items():  # type: ignore[union-attr]
                if cat not in catalog_columns:
                    missing.append(f"{cat}: bu firmanın katalog sütunlarında yok")
                    continue
                real = _column(names, str(source))
                if real is None:
                    missing.append(f"{cat}: '{source}' sütunu tabloda yok")
                else:
                    cols[cat] = {"column": real}
            if "kod" in cols:
                products = {"table": table["key"], "columns": cols}
            else:
                missing.append("ürün kodu sütunu bulunamadığı için ürün eşlemesi önerilmedi")
    if template.stock:
        table = _find_table(tables, template.stock)
        if table is None:
            missing.append(f"stok tablosu: {template.stock['table']}")
        else:
            names = [str(c["name"]) for c in table["columns"]]  # type: ignore[index]
            code, qty = _column(names, str(template.stock["kod"])), _column(names, str(template.stock["miktar"]))
            reserved_name = template.stock.get("rezerve")
            reserved = _column(names, str(reserved_name)) if reserved_name else None
            if reserved_name and reserved is None:
                missing.append(f"rezerve: '{reserved_name}' sütunu tabloda yok")
            if code is None:
                missing.append(f"stok ürün kodu: '{template.stock['kod']}' sütunu tabloda yok")
            if qty is None:
                missing.append(f"stok miktarı: '{template.stock['miktar']}' sütunu tabloda yok")
            if code and qty:
                stock = {"table": table["key"], "code": code, "quantity": qty, "reserved": reserved}
    return {"suggest": {"products": products, "stock": stock}, "queries": {}, "missing": missing}


def _real_columns(table: Mapping[str, object]) -> list[str]:
    return [str(c["name"]) for c in table["columns"]]  # type: ignore[index]


def _resolve_joins(part: Mapping[str, object], main: Mapping[str, object], tables: Sequence[Mapping[str, object]], missing: list[str]) -> list[dict[str, object]] | None:
    out: list[dict[str, object]] = []
    ok = True
    for join in part.get("joins") or []:  # type: ignore[union-attr]
        other = _find_table(tables, {"table": join["table"], "schema": join.get("schema")})
        if other is None:
            missing.append(f"birleştirilen tablo: {join['table']}")
            ok = False
            continue
        main_col, other_col = _column(_real_columns(main), str(join["main"])), _column(_real_columns(other), str(join["other"]))
        if main_col is None or other_col is None:
            missing.append(f"birleştirme sütunu: {join['name']} ({join['main']} / {join['other']})")
            ok = False
            continue
        out.append({"name": join["name"], "table": other["key"], "main": main_col, "other": other_col, "inner": join["inner"]})
    return out if ok else None


def _resolve_ref(ref: str, main: Mapping[str, object], joins: Sequence[Mapping[str, object]], tables: Sequence[Mapping[str, object]]) -> dict[str, object] | None:
    """'sutun' ya da 'birlestirme.sutun' başvurusunu gerçek sütun yazılışıyla çözer; bulunamazsa None."""
    if "." in ref:
        name, column = ref.split(".", 1)
        for join in joins:
            if join["name"] == name:
                table = next(t for t in tables if t["key"] == join["table"])
                real = _column(_real_columns(table), column)
                return {"column": real, "join": name} if real else None
        return None
    real = _column(_real_columns(main), ref)
    return {"column": real} if real else None


def _apply_joined(template: ProgramTemplate, tables: Sequence[Mapping[str, object]], catalog_columns: Sequence[str]) -> dict[str, object]:
    """Birleştirme içeren şablon: öneri yerine doğrudan SELECT sorguları üretilir (panel \"elle sorgu\" kipine geçer, kullanıcı önizler)."""
    missing: list[str] = []
    queries: dict[str, str] = {}
    dialect = template.dialect
    if template.products:
        part = template.products
        main = _find_table(tables, part)
        if main is None:
            missing.append(f"ürün tablosu: {part['table']}")
        else:
            joins = _resolve_joins(part, main, tables, missing)
            cols: dict[str, object] = {}
            for cat, source in part["columns"].items():  # type: ignore[union-attr]
                if cat not in catalog_columns:
                    missing.append(f"{cat}: bu firmanın katalog sütunlarında yok")
                    continue
                ref = _resolve_ref(str(source), main, joins or [], tables) if joins is not None else None
                if ref is None:
                    if joins is not None:
                        missing.append(f"{cat}: '{source}' sütunu bulunamadı")
                else:
                    cols[cat] = ref
            if joins is not None and "kod" in cols:
                try:
                    queries["urun_sorgusu"] = build_products_joined(dialect, catalog_columns, tables, {"table": main["key"], "joins": joins, "columns": cols})
                except MappingError as exc:
                    missing.append(f"ürün sorgusu kurulamadı: {exc}")
            elif joins is not None:
                missing.append("ürün kodu sütunu bulunamadığı için ürün sorgusu kurulmadı")
    if template.stock:
        part = template.stock
        main = _find_table(tables, part)
        if main is None:
            missing.append(f"stok tablosu: {part['table']}")
        else:
            joins = _resolve_joins(part, main, tables, missing)
            refs = {k: (_resolve_ref(str(part[k]), main, joins or [], tables) if joins is not None and part.get(k) else None) for k in ("kod", "miktar", "rezerve")}
            if joins is not None:
                for key, label in (("kod", "stok ürün kodu"), ("miktar", "stok miktarı"), ("rezerve", "rezerve")):
                    if part.get(key) and refs[key] is None:
                        missing.append(f"{label}: '{part[key]}' sütunu bulunamadı")
                if refs["kod"] and refs["miktar"]:
                    try:
                        queries["stok_sorgusu"] = build_stock_joined(dialect, tables, {"table": main["key"], "joins": joins, "code": refs["kod"],
                                                                                          "quantity": refs["miktar"], "reserved": refs["rezerve"]})
                    except MappingError as exc:
                        missing.append(f"stok sorgusu kurulamadı: {exc}")
    return {"suggest": {"products": None, "stock": None}, "queries": queries, "missing": missing}


def apply_template(template: ProgramTemplate, tables: Sequence[Mapping[str, object]], catalog_columns: Sequence[str]) -> dict[str, object]:
    """Şablonu gerçek şemaya uygular. Döner: ``suggest`` (sihirbazla aynı biçim; birleştirmesiz şablon), ``queries`` (birleştirmeli şablon:
    hazır SELECT sorguları) ve ``missing`` (bulunamayanlar, kullanıcıya gösterilir)."""
    joined = any((part or {}).get("joins") for part in (template.products, template.stock))
    return _apply_joined(template, tables, catalog_columns) if joined else _apply_simple(template, tables, catalog_columns)
