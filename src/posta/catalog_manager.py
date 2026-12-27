"""Panelden yönetilen katalog (9.3): sürümler, atomik geçiş, geri alma, "güncelleniyor" kipi.

`ManagedCatalog` bir `CatalogSource`'tur; çekirdek onu dosyadan yüklenen katalogdan ayırt etmez.
Her katalog sürümü (yükleme, tek kayıt düzenleme) ham CSV baytlarıyla veritabanında saklanır, böylece
- geçiş tek adımdır: etkin sürüm numarası tek UPDATE ile değişir, yarım katalog görülmez;
- geri alma, eski sürümü yeniden etkin yapmaktır;
- API süreci ile kuyruk işçisi aynı veritabanını okur, her çağrıda etkin sürüm değiştiyse katalog yeniden kurulur.

Sürüm kimliği (`version`) etkin sürümü, "güncelleniyor" kipini ve "kontrol edildi" tarihini içerir; biri değişince
cevap önbelleği kendiliğinden geçersiz olur.

"Güncelleniyor" kipinde katalog eski sayılır: cevaplar stok ve fiyat söylemez, "uzmanlarımız iletecek" der
(eski katalog kuralıyla aynı yol), diğer cevaplar akmaya devam eder.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from .catalog import CatalogError, Item, LoadResult, load_catalog_data, normalize_header, parse_decimal
from .prefilter import _fold
from .catalog_source import Criteria, SqliteCatalog
from .db import epoch, transaction
from .profile import Profile

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_REPORT_ISSUES = 50
MAX_DIFF_SAMPLES = 10

_SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_version (
    id INTEGER PRIMARY KEY, created_at INTEGER NOT NULL, actor TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
    fingerprint TEXT NOT NULL, data BLOB NOT NULL, item_count INTEGER NOT NULL, error_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS catalog_state (
    id INTEGER PRIMARY KEY CHECK (id = 1), active_id INTEGER NOT NULL, maintenance INTEGER NOT NULL DEFAULT 0,
    checked_on TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS catalog_pending (
    id INTEGER PRIMARY KEY CHECK (id = 1), created_at INTEGER NOT NULL, actor TEXT NOT NULL,
    data BLOB NOT NULL, report TEXT NOT NULL
);
"""


class CatalogUpdateError(ValueError):
    """Yükleme/düzenleme uygulanamaz (kullanıcıya gösterilecek açıklamayla)."""


@dataclass(frozen=True)
class VersionInfo:
    id: int
    created_at: int
    actor: str
    note: str
    fingerprint: str
    item_count: int
    error_count: int
    active: bool


class ManagedCatalog:
    def __init__(self, profile: Profile, conn: sqlite3.Connection) -> None:
        self.profile = profile
        self.conn = conn
        self._lock = threading.RLock()
        self._loaded_id = 0
        self._inner: SqliteCatalog | None = None
        self._maintenance = False
        self._checked_on: date | None = None
        conn.executescript(_SCHEMA)
        if conn.execute("SELECT 1 FROM catalog_state").fetchone() is None:
            self._seed_from_profile()
        self._sync()

    def _seed_from_profile(self) -> None:
        data = self.profile.catalog_path.read_bytes()
        result = load_catalog_data(self.profile, data, label=str(self.profile.catalog_path))
        with transaction(self.conn) as c:
            vid = self._insert_version(c, data, result, "kurulum", "profildeki katalog dosyası", epoch(datetime.now(timezone.utc)))
            c.execute("INSERT INTO catalog_state(id, active_id) VALUES (1, ?)", (vid,))

    # --- CatalogSource ---------------------------------------------------

    def _sync(self) -> SqliteCatalog:
        with self._lock:
            row = self.conn.execute("SELECT active_id, maintenance, checked_on FROM catalog_state").fetchone()
            self._maintenance = bool(row["maintenance"])
            self._checked_on = date.fromisoformat(row["checked_on"]) if row["checked_on"] else None
            if row["active_id"] != self._loaded_id or self._inner is None:
                data = self.conn.execute("SELECT data FROM catalog_version WHERE id=?", (row["active_id"],)).fetchone()[0]
                result = load_catalog_data(self.profile, bytes(data))
                assert result.catalog is not None
                self._inner = SqliteCatalog(self.profile, result.catalog, result)
                self._loaded_id = row["active_id"]
            return self._inner

    @property
    def version(self) -> str:
        inner = self._sync()
        suffix = ("+guncelleniyor" if self._maintenance else "") + (f"+kontrol:{self._checked_on}" if self._checked_on else "")
        return f"v{self._loaded_id}:{inner.version}{suffix}"

    @property
    def updated_at(self) -> date | None:
        inner = self._sync()
        dates = [d for d in (inner.updated_at, self._checked_on) if d]
        return max(dates) if dates else None

    def is_stale(self, today: date, max_age_days: int) -> bool:
        inner = self._sync()
        if self._maintenance:
            return True
        if self._checked_on and (today - self._checked_on).days <= max_age_days:
            return False
        return inner.is_stale(today, max_age_days)

    def search(self, criteria: Criteria) -> list[Item]:
        return self._sync().search(criteria)

    # --- okuma ------------------------------------------------------------

    @property
    def maintenance(self) -> bool:
        self._sync()
        return self._maintenance

    @property
    def checked_on(self) -> date | None:
        self._sync()
        return self._checked_on

    @property
    def active_id(self) -> int:
        self._sync()
        return self._loaded_id

    def items(self) -> list[Item]:
        return list(self._sync().all_items())

    def versions(self, limit: int = 20) -> list[VersionInfo]:
        active = self.active_id
        rows = self.conn.execute(
            "SELECT id, created_at, actor, note, fingerprint, item_count, error_count FROM catalog_version "
            "ORDER BY id DESC LIMIT ?", (max(1, min(limit, 100)),)).fetchall()
        return [VersionInfo(r["id"], r["created_at"], r["actor"], r["note"], r["fingerprint"], r["item_count"],
                            r["error_count"], r["id"] == active) for r in rows]

    # --- yükleme: önce rapor, onayla uygula ---------------------------------

    def preview(self, data: bytes, actor: str, now: datetime) -> dict[str, object]:
        """Dosyayı doğrular ve karşılaştırma raporu üretir; hiçbir şey etkinleştirmez. Tek bekleyen yükleme tutulur."""
        if len(data) > MAX_UPLOAD_BYTES:
            raise CatalogUpdateError(f"dosya çok büyük (en fazla {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)")
        try:
            result = load_catalog_data(self.profile, data, label="yüklenen dosya")
        except CatalogError as exc:
            raise CatalogUpdateError(str(exc)) from exc
        report = self._report(result)
        with transaction(self.conn) as c:
            c.execute("INSERT OR REPLACE INTO catalog_pending(id, created_at, actor, data, report) VALUES (1,?,?,?,?)",
                      (epoch(now), actor, data, json.dumps(report, ensure_ascii=False)))
        return report

    def apply_pending(self, fingerprint: str, actor: str, now: datetime, accept_errors: bool = False) -> int:
        row = self.conn.execute("SELECT data, report FROM catalog_pending WHERE id=1").fetchone()
        if row is None:
            raise CatalogUpdateError("bekleyen yükleme yok; dosyayı yeniden yükleyin")
        report = json.loads(row["report"])
        if report["fingerprint"] != fingerprint:
            raise CatalogUpdateError("bekleyen yükleme değişmiş; dosyayı yeniden yükleyin")
        if report["error_count"] and not accept_errors:
            raise CatalogUpdateError("hatalı satırlar var; atlanacaklarını onaylamadan uygulanamaz")
        data = bytes(row["data"])
        result = load_catalog_data(self.profile, data)
        with transaction(self.conn) as c:
            vid = self._insert_version(c, data, result, actor, "panelden yüklendi", epoch(now))
            c.execute("UPDATE catalog_state SET active_id=?", (vid,))
            c.execute("DELETE FROM catalog_pending")
        return vid

    def discard_pending(self) -> None:
        self.conn.execute("DELETE FROM catalog_pending")

    def rollback(self, version_id: int, actor: str, now: datetime) -> None:
        with transaction(self.conn) as c:
            if c.execute("SELECT 1 FROM catalog_version WHERE id=?", (version_id,)).fetchone() is None:
                raise CatalogUpdateError("böyle bir katalog sürümü yok")
            c.execute("UPDATE catalog_state SET active_id=?", (version_id,))

    # --- kip ve işaretler -------------------------------------------------

    def set_maintenance(self, on: bool) -> None:
        self.conn.execute("UPDATE catalog_state SET maintenance=?", (1 if on else 0,))

    def mark_checked(self, today: date) -> None:
        """Veri aynı kalsa da güncel olduğunu onaylar: eski katalog uyarısı kalkar, işlem kayda geçer (çağıran)."""
        self.conn.execute("UPDATE catalog_state SET checked_on=?", (today.isoformat(),))

    # --- tek kayıt düzenleme -----------------------------------------------

    def edit_item(self, code: str, *, stock: str | None, price: str | None, actor: str, now: datetime,
                  today: date) -> tuple[Item, Item]:
        """Bir kaydın stok ve/veya fiyatını değiştirir; sonuç yeni bir katalog sürümüdür. (eski, yeni) döner."""
        pairs = self.edit_items([(code, stock, price)], actor=actor, now=now, today=today, note=f"{code} düzenlendi")
        return pairs[0]

    def edit_items(self, changes: list[tuple[str, str | None, str | None]], *, actor: str, now: datetime, today: date,
                   note: str) -> list[tuple[Item, Item]]:
        """Birden çok kaydın stok/fiyatını TEK katalog sürümünde değiştirir; biri geçersizse hiçbiri uygulanmaz.
        `changes`: (kod, stok, fiyat). Her kayıt için (eski, yeni) döner."""
        profile = self.profile
        if not changes:
            raise CatalogUpdateError("değişiklik listesi boş")
        if len({c for c, _, _ in changes}) != len(changes):
            raise CatalogUpdateError("aynı kod birden çok kez verilmiş")
        if any(st is not None for _, st, _ in changes) and not profile.stock_field:
            raise CatalogUpdateError("bu profilde stok alanı yok")
        if any(pr is not None for _, _, pr in changes) and not profile.price_field:
            raise CatalogUpdateError("bu profilde fiyat alanı yok")

        row = self.conn.execute("SELECT data FROM catalog_version WHERE id=?", (self.active_id,)).fetchone()
        text, delimiter = _decode_csv(bytes(row[0]))
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        header = [normalize_header(h) for h in rows[0]]
        code_col = header.index(profile.code_field)
        by_code = {r[code_col].strip(): r for r in rows[1:] if len(r) == len(header)}
        current = {i.code: i for i in self.items()}
        olds: list[Item] = []
        for code, stock, price in changes:
            if stock is None and price is None:
                raise CatalogUpdateError(f"{code}: stok veya fiyat verilmeli")
            new_stock = self._plain_number(stock, "stok", max_decimals=3) if stock is not None else None
            new_price = self._plain_number(price, "fiyat", max_decimals=4) if price is not None else None
            target = by_code.get(code)
            if target is None or code not in current:
                raise CatalogUpdateError("kayıt bulunamadı" if len(changes) == 1 else f"{code}: kayıt bulunamadı")
            olds.append(current[code])
            if new_stock is not None:
                target[header.index(profile.stock_field)] = new_stock  # type: ignore[arg-type]
            if new_price is not None:
                target[header.index(profile.price_field)] = new_price  # type: ignore[arg-type]
            if profile.updated_field:
                target[header.index(profile.updated_field)] = today.isoformat()

        out = io.StringIO()
        csv.writer(out, delimiter=delimiter, lineterminator="\n").writerows(rows)
        data = out.getvalue().encode("utf-8")
        result = load_catalog_data(profile, data)
        if result.errors:
            raise CatalogUpdateError("değişiklik kataloğu geçersiz kılıyor: " + str(result.errors[0]))
        with transaction(self.conn) as c:
            vid = self._insert_version(c, data, result, actor, note, epoch(now))
            c.execute("UPDATE catalog_state SET active_id=?", (vid,))
        after = {i.code: i for i in self.items()}
        return [(old, after[old.code]) for old in olds]

    def add_item(self, values: dict[str, str], *, actor: str, now: datetime, today: date) -> tuple[Item, list[str]]:
        """Yeni bir kayıt ekler; sonuç yeni bir katalog sürümüdür. Değerler profildeki sütun adlarıyla gelir.
        (kayıt, uyarılar) döner. Geçersizse CatalogUpdateError (kullanıcıya gösterilecek açıklamayla)."""
        profile = self.profile
        given = {k: (v or "").strip() for k, v in values.items()}
        code = given.get(profile.code_field, "")
        if not code:
            raise CatalogUpdateError(f"{profile.code_field}: boş olamaz")
        if any(_fold(i.code).strip() == _fold(code).strip() for i in self.items()):
            raise CatalogUpdateError(f"{code!r} kodlu bir kayıt zaten var; düzenlemek için listeden açın")
        if "\n" in code or "\r" in code:
            raise CatalogUpdateError(f"{profile.code_field}: tek satır olmalı")

        warnings: list[str] = []
        cells: dict[str, str] = {profile.code_field: code}
        for spec in profile.fields:
            if not spec.in_catalog:
                continue
            raw = given.get(spec.name, "")
            if "\n" in raw or "\r" in raw:
                raise CatalogUpdateError(f"{spec.name}: tek satır olmalı")
            if spec.type == "sayi" and raw:
                raw = self._plain_number(raw, spec.name.replace("_", " "), max_decimals=4)
            elif spec.type == "metin" and raw and spec.synonyms:
                known = {_fold(c).strip() for c in spec.synonyms}
                if _fold(raw).strip() not in known:
                    warnings.append(f"{spec.name.replace('_', ' ')}: {raw!r} profil sözlüğünde yok; müşteri bu değeri sorduğunda "
                                    "eşleşmeyebilir (sözlüğe profil dosyasından eklenir)")
            if spec.required and not raw:
                raise CatalogUpdateError(f"{spec.name.replace('_', ' ')}: boş olamaz")
            cells[spec.name] = raw
        if profile.stock_field:
            raw = given.get(profile.stock_field, "")
            cells[profile.stock_field] = self._plain_number(raw, "stok", max_decimals=3) if raw else ""
        if profile.price_field:
            raw = given.get(profile.price_field, "")
            cells[profile.price_field] = self._plain_number(raw, "fiyat", max_decimals=4) if raw else ""
            currency = given.get(profile.currency_field or "", "")
            vat = given.get(profile.vat_status_field or "", "")
            if raw and not (currency and vat):
                raise CatalogUpdateError("fiyat yazıldıysa para birimi ve KDV durumu da seçilmeli (aksi halde fiyat cevaplarda yazılmaz)")
            cells[profile.currency_field] = currency  # type: ignore[index]
            cells[profile.vat_status_field] = vat  # type: ignore[index]
            if profile.vat_rate_field:
                rate = given.get(profile.vat_rate_field, "")
                cells[profile.vat_rate_field] = self._plain_number(rate, "KDV oranı", max_decimals=2) if rate else ""
        if profile.updated_field:
            cells[profile.updated_field] = today.isoformat()

        row = self.conn.execute("SELECT data FROM catalog_version WHERE id=?", (self.active_id,)).fetchone()
        text, delimiter = _decode_csv(bytes(row[0]))
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
        header = [normalize_header(h) for h in rows[0]]
        rows.append([cells.get(h, "") for h in header])
        out = io.StringIO()
        csv.writer(out, delimiter=delimiter, lineterminator="\n").writerows(rows)
        data = out.getvalue().encode("utf-8")
        result = load_catalog_data(profile, data)
        if result.errors:
            raise CatalogUpdateError("kayıt kataloğu geçersiz kılıyor: " + str(result.errors[-1]))
        with transaction(self.conn) as c:
            vid = self._insert_version(c, data, result, actor, f"{code} eklendi", epoch(now))
            c.execute("UPDATE catalog_state SET active_id=?", (vid,))
        return next(i for i in self.items() if i.code == code), warnings

    def template_csv(self) -> bytes:
        """Boş şablon: yalnız başlık satırı, profilin sütunlarıyla (yeni CSV hazırlayan için)."""
        out = io.StringIO()
        csv.writer(out, lineterminator="\n").writerow(self.profile.catalog_columns())
        return out.getvalue().encode("utf-8")

    def columns(self) -> list[dict[str, object]]:
        """Panelin ekleme formu için sütun açıklamaları (profilden)."""
        p = self.profile
        cols: list[dict[str, object]] = [{"name": p.code_field, "kind": "code", "label": "Ürün kodu", "required": True}]
        for spec in p.fields:
            if spec.in_catalog:
                cols.append({"name": spec.name, "kind": "number" if spec.type == "sayi" else "text", "required": spec.required,
                             "label": spec.label or spec.name.replace("_", " ").capitalize(), "help": spec.question,
                             "options": list(spec.synonyms) if spec.synonyms else []})
        if p.stock_field:
            cols.append({"name": p.stock_field, "kind": "stock", "label": "Stok", "required": False})
        if p.price_field:
            cols.append({"name": p.price_field, "kind": "price", "label": "Birim fiyat", "required": False})
            cols.append({"name": p.currency_field, "kind": "currency", "label": "Para birimi", "required": False,
                         "options": ["TL", "USD", "EUR", "GBP"]})
            cols.append({"name": p.vat_status_field, "kind": "vat_status", "label": "KDV", "required": False,
                         "options": ["dahil", "haric"]})
            if p.vat_rate_field:
                cols.append({"name": p.vat_rate_field, "kind": "vat_rate", "label": "KDV oranı (%)", "required": False})
        return cols

    @staticmethod
    def _plain_number(text: str, label: str, max_decimals: int) -> str:
        """Kullanıcı girdisini katalog biçimine çevirir (ondalık virgül, belirsiz binlik yok)."""
        try:
            value = parse_decimal(text)
        except ValueError as exc:
            raise CatalogUpdateError(f"{label}: {exc}") from exc
        if value is None or value < 0:
            raise CatalogUpdateError(f"{label}: boş veya negatif olamaz")
        try:
            quantized = value.quantize(Decimal(1).scaleb(-max_decimals))
        except InvalidOperation as exc:
            raise CatalogUpdateError(f"{label}: sayı çok büyük") from exc
        if quantized != value:
            raise CatalogUpdateError(f"{label}: en fazla {max_decimals} ondalık basamak")
        out = format(value.normalize(), "f")
        if "." in out:
            head, tail = out.split(".")
            out = f"{head},{tail.ljust(4, '0') if len(tail) == 3 else tail}"  # "0,125" belirsiz sayılır
        return out

    # --- iç ---------------------------------------------------------------

    def _insert_version(self, c: sqlite3.Connection, data: bytes, result: LoadResult, actor: str, note: str,
                        at: int) -> int:
        assert result.catalog is not None
        cur = c.execute(
            "INSERT INTO catalog_version(created_at, actor, note, fingerprint, data, item_count, error_count) "
            "VALUES (?,?,?,?,?,?,?)",
            (at, actor, note, hashlib.sha256(data).hexdigest()[:12], data, len(result.catalog.items), len(result.errors)))
        return int(cur.lastrowid)

    def _report(self, result: LoadResult) -> dict[str, object]:
        assert result.catalog is not None
        new = {i.code: i for i in result.catalog.items}
        old = {i.code: i for i in self._sync().all_items()}
        added = sorted(set(new) - set(old))
        removed = sorted(set(old) - set(new))
        price_changed = [c for c in new if c in old and _price_key(new[c]) != _price_key(old[c])]
        stock_changed = [c for c in new if c in old and new[c].stock != old[c].stock]
        return {
            "fingerprint": result.catalog.fingerprint,
            "item_count": len(new),
            "error_count": len(result.errors),
            "errors": [str(e) for e in result.errors[:MAX_REPORT_ISSUES]],
            "warnings": [str(w) for w in result.warnings[:MAX_REPORT_ISSUES]],
            "updated_at": result.catalog.updated_at.isoformat() if result.catalog.updated_at else None,
            "diff": {
                "added": len(added), "removed": len(removed),
                "price_changed": len(price_changed), "stock_changed": len(stock_changed),
                "added_sample": added[:MAX_DIFF_SAMPLES], "removed_sample": removed[:MAX_DIFF_SAMPLES],
                "price_changed_sample": price_changed[:MAX_DIFF_SAMPLES],
            },
        }


def _price_key(item: Item) -> tuple[object, ...] | None:
    p = item.price
    return None if p is None else (p.amount, p.currency, p.vat_status, p.vat_rate)


def _decode_csv(data: bytes) -> tuple[str, str]:
    from .catalog import _decode, _delimiter

    text = _decode(data, [])
    first = text.splitlines()[0] if text.splitlines() else ""
    return text, _delimiter(first)
