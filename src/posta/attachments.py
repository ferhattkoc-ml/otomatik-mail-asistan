"""Ek okuma, 1. basamak (Aşama 4): Excel (.xlsx), CSV ve metin katmanı olan PDF'ten sipariş/teklif kalemleri çıkarır.

KURALLA çalışır: model yok, dışarıya veri çıkmaz. Ek içeriği güvenilmeyen girdidir; yalnız **tablo hücreleri** okunur, içindeki
yazılar talimat olarak yorumlanmaz, formül hesaplanmaz (yalnız kayıtlı değerler okunur), makro çalışmaz.

Güvenli tarafta kalmak için "hep ya da hiç": ekin her satırı sayıya, koda ya da profil alanına bağlanamazsa, ya da ekteki dosyalardan
biri okunamıyorsa HİÇBİR kalem döndürülmez ve mail bugünkü gibi insana devredilir ("ekinizi aldık"). Emin olunmayan satır sessizce
atlanmaz. Katalog kodu verilen satırlarda kodun karşılığı kataloğa bakılarak çözülür; tabloda ayrıca ölçü/malzeme varsa ve katalogla
çelişiyorsa satır okunamaz sayılır.

Ekten okunan kalemler hiçbir zaman otomatik gönderilmez (boru hattı taslağa düşürür); fiyat ve stok yine yalnız katalogdan gelir.
"""

from __future__ import annotations

import base64
import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Mapping

from .models import Attachment, Email
from .prefilter import _fold
from .profile import Profile

MAX_FILE_BYTES = 5 * 1024 * 1024        # tek ek (saklanan ve okunan)
MAX_TOTAL_BYTES = 10 * 1024 * 1024      # bir maildeki toplam
MAX_FILES = 3
MAX_ROWS = 300                          # bir ekteki taranan satır
MAX_SHEETS = 3
MAX_PDF_PAGES = 10
MAX_ITEMS = 50                          # kalem sayısı üst sınırı (aşılırsa okunamadı)
MAX_UNZIPPED = 60 * 1024 * 1024         # xlsx açıldığında toplam boyut (zip bombası sınırı)
HEADER_SCAN_ROWS = 15

XLSX = "xlsx"
CSV = "csv"
PDF = "pdf"
IMAGE = "image"

_TYPES = {
    "xlsx": XLSX, "csv": CSV, "pdf": PDF, "png": IMAGE, "jpg": IMAGE, "jpeg": IMAGE, "tif": IMAGE, "tiff": IMAGE,
}
_CTYPES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": XLSX, "text/csv": CSV, "application/pdf": PDF,
    "image/png": IMAGE, "image/jpeg": IMAGE, "image/tiff": IMAGE,
}
MAX_IMAGES = 5                          # OCR'a verilen görüntü sayısı (bir ek, taranmış PDF sayfaları dahil)

_CODE_NAMES = {"kod", "urun kodu", "stok kodu", "kalem kodu", "sku", "parca no", "parca kodu", "malzeme kodu", "urun no", "code"}
_QTY_NAMES = {"adet", "miktar", "adedi", "miktari", "qty", "quantity", "talep adedi", "siparis adedi", "siparis miktari"}
_TOTAL_ROW = re.compile(r"^(genel\s+)?toplam|^total|^ara\s+toplam")


def attachment_kind(att: Attachment) -> str | None:
    """Okunabilir tür (xlsx/csv/pdf) ya da None."""
    name = att.filename.lower()
    ext = name.rsplit(".", 1)[-1] if "." in name else ""
    return _TYPES.get(ext) or _CTYPES.get(att.content_type.lower())


def storable(att: Attachment, taken: int, count: int, ocr_ready: bool | None = None) -> bool:
    """Mail ayrıştırılırken ek baytları saklansın mı? (Yalnız okunabilir türler, sınırlar içinde; görüntü yalnız OCR hazırsa.)"""
    kind = attachment_kind(att)
    if kind is None:
        return False
    if kind == IMAGE:
        from . import ocr
        if not (ocr.available() if ocr_ready is None else ocr_ready):
            return False
    return 0 < att.size <= MAX_FILE_BYTES and taken + att.size <= MAX_TOTAL_BYTES and count < MAX_FILES


def encode(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


# --- tablo okuma -------------------------------------------------------------------------------------------------------

Table = list[list[str]]


class Unreadable(Exception):
    """Ek okunamadı (neden kısa ve veri içermez)."""


class Scanned(Exception):
    """PDF'te metin katmanı yok; sayfalardaki görüntüler (varsa) OCR'a verilir."""

    def __init__(self, images: list[bytes]) -> None:
        super().__init__("metin katmanı yok")
        self.images = images


def _pdf_images(data: bytes) -> list[bytes]:
    from pypdf import PdfReader
    out: list[bytes] = []
    try:
        for page in PdfReader(io.BytesIO(data)).pages[:MAX_PDF_PAGES]:
            for img in page.images:
                out.append(img.data)
                if len(out) > MAX_IMAGES:
                    return out
    except Exception:  # noqa: BLE001
        return []
    return out


def _ocr_table(engine, images: list[bytes]) -> Table:
    """Görüntüleri OCR'dan geçirip tabloya çevirir. Güveni düşük tek bir satır bile varsa okunamadı sayılır."""
    from .ocr import MIN_LINE_CONFIDENCE, OcrError
    if not images:
        raise Unreadable("OCR için görüntü yok")
    if len(images) > MAX_IMAGES:
        raise Unreadable("çok sayıda sayfa/görüntü")
    rows: Table = []
    for image in images:
        try:
            lines = engine.recognize(image)
        except OcrError:
            raise Unreadable("görüntü okunamadı") from None
        for line in lines:
            if line.confidence < MIN_LINE_CONFIDENCE:
                raise Unreadable("OCR güveni düşük")
            cells = [c.strip() for c in re.split(r"\s{2,}|\t|\|", line.text) if c.strip()]
            rows.append(cells if len(cells) > 1 else line.text.split())
        if len(rows) > MAX_ROWS:
            raise Unreadable("satır sayısı sınırı aşıldı")
    if not rows:
        raise Unreadable("OCR metin bulamadı")
    return rows


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "evet" if value else "hayır"
    if isinstance(value, float) and value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return " ".join(str(value).split())


def _read_csv(data: bytes) -> Table:
    for encoding in ("utf-8-sig", "cp1254", "latin-1"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover - latin-1 her baytı çözer
        raise Unreadable("karakter kümesi çözülemedi")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=";,\t|")
    except csv.Error:
        dialect = csv.excel
    rows: Table = []
    for row in csv.reader(io.StringIO(text), dialect):
        rows.append([_text(c) for c in row])
        if len(rows) > MAX_ROWS:
            raise Unreadable("satır sayısı sınırı aşıldı")
    return rows


def _read_xlsx(data: bytes) -> list[Table]:
    try:
        import openpyxl
    except ImportError:
        raise Unreadable("Excel okuma paketi kurulu değil") from None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise Unreadable("dosya açılınca çok büyük")
            if any(i.filename.lower().endswith("vbaproject.bin") for i in z.infolist()):
                raise Unreadable("makro içeren dosya")
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)  # formül hesaplanmaz, kayıtlı değer okunur
    except Unreadable:
        raise
    except Exception:  # noqa: BLE001 - bozuk/şifreli dosya; ayrıntı yazılmaz
        raise Unreadable("Excel dosyası açılamadı") from None
    tables: list[Table] = []
    try:
        for ws in wb.worksheets[:MAX_SHEETS]:
            rows: Table = []
            for row in ws.iter_rows(values_only=True):
                rows.append([_text(c) for c in row])
                if len(rows) > MAX_ROWS:
                    raise Unreadable("satır sayısı sınırı aşıldı")
            tables.append(rows)
    finally:
        wb.close()
    return tables


def _read_pdf(data: bytes) -> Table:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise Unreadable("PDF okuma paketi kurulu değil") from None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Unreadable("şifreli PDF")
        pages = reader.pages[:MAX_PDF_PAGES]
        text = "\n".join((p.extract_text() or "") for p in pages)
    except Unreadable:
        raise
    except Exception:  # noqa: BLE001
        raise Unreadable("PDF açılamadı") from None
    if not text.strip():
        raise Scanned(_pdf_images(data))
    rows: Table = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        cells = [c.strip() for c in re.split(r"\s{2,}|\t|\|", line) if c.strip()]
        rows.append(cells if len(cells) > 1 else line.split())
        if len(rows) > MAX_ROWS:
            raise Unreadable("satır sayısı sınırı aşıldı")
    return rows


def read_tables(att: Attachment, ocr_engine=None) -> tuple[list[Table], bool]:
    """(tablolar, OCR ile mi okundu)."""
    kind = attachment_kind(att)
    if kind is None:
        raise Unreadable("desteklenmeyen dosya türü")
    if not att.data:
        raise Unreadable("ek içeriği saklanmamış")
    try:
        data = base64.b64decode(att.data, validate=True)
    except Exception:  # noqa: BLE001
        raise Unreadable("ek içeriği bozuk") from None
    if len(data) > MAX_FILE_BYTES:
        raise Unreadable("dosya çok büyük")
    if kind == CSV:
        return [_read_csv(data)], False
    if kind == XLSX:
        return _read_xlsx(data), False
    if kind == IMAGE:
        if ocr_engine is None:
            raise Unreadable("görüntü: OCR kurulu değil")
        return [_ocr_table(ocr_engine, [data])], True
    try:
        return [_read_pdf(data)], False
    except Scanned as scan:
        if ocr_engine is None:
            raise Unreadable("PDF'te metin katmanı yok (taranmış), OCR kurulu değil") from None
        return [_ocr_table(ocr_engine, scan.images)], True


# --- tablo -> kalem ---------------------------------------------------------------------------------------------------


def _names_for(spec) -> set[str]:
    out = {_fold(spec.name).replace("_", " ")}
    base = re.sub(r"_(mm|cm|m|kg|g|adet|cm2|m2)$", "", spec.name)
    out.add(_fold(base).replace("_", " "))
    if spec.label:
        out.add(_fold(spec.label))
    return {n for n in out if n}


def _column_map(profile: Profile, header: list[str]) -> dict[int, str]:
    """Başlık satırından sütun -> rol ("kod", "miktar" ya da profil alan adı). Aynı rol iki sütunda varsa belirsizdir (boş döner)."""
    names: dict[str, str] = {}
    for n in _CODE_NAMES:
        names[n] = "__kod"
    if profile.quantity_field:
        for n in _QTY_NAMES:
            names[n] = profile.quantity_field
    for spec in profile.fields:
        for n in _names_for(spec):
            names.setdefault(n, spec.name)
    mapping: dict[int, str] = {}
    seen: dict[str, int] = {}
    for i, cell in enumerate(header):
        key = re.sub(r"\s*\([^)]*\)\s*", " ", _fold(cell)).strip()      # "Çap (mm)" -> "cap"
        role = names.get(key) or names.get(_fold(cell).strip())
        if role is None:
            continue
        if role in seen:
            return {}
        seen[role] = i
        mapping[i] = role
    return mapping


def _find_header(profile: Profile, rows: Table) -> tuple[int, dict[int, str]] | None:
    for n, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        mapping = _column_map(profile, row)
        roles = set(mapping.values())
        data_roles = roles - ({profile.quantity_field} if profile.quantity_field else set())
        if len(mapping) >= 2 and data_roles:
            return n, mapping
    return None


def _number(value: str) -> Decimal | None:
    t = value.replace("\u00a0", "").strip()
    if not t:
        return None
    if "," in t and "." in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        t = t.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def _fmt(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, float):
        return format(value, "g")
    return str(value)


def _conflicts(profile: Profile, item, cells: Mapping[str, str]) -> bool:
    """Tabloda kodla birlikte ölçü/malzeme de yazılıysa ve katalogla çelişiyorsa True."""
    for name, cell in cells.items():
        if name == "__kod" or name == profile.quantity_field or not cell:
            continue
        spec = profile.field(name)
        have = item.values.get(name)
        if have is None:
            continue
        if spec.type == "sayi":
            num = _number(re.sub(r"[^\d.,]", "", cell))
            if num is not None and float(num) != float(have):
                return True
        elif _fold(str(have)) not in _fold(cell) and _fold(cell) not in _fold(str(have)):
            return True
    return False


@dataclass
class ReadResult:
    items: list[dict[str, str | None]] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)   # okunamadıysa neden(ler); veri içermez
    files: int = 0

    @property
    def ok(self) -> bool:
        return bool(self.items) and not self.reasons


def _items_from_table(profile: Profile, catalog, rows: Table, by_code: Mapping[str, object] | None, strict: bool = False) -> tuple[list[dict], list[str]]:
    """`strict` (OCR): yalnız katalog koduyla bağlanan satırlar kabul edilir; harf/ölçü yanlış okunabileceği için serbest metin satırı okunamaz sayılır
    ve miktar yalnız rakamlardan oluşmalıdır."""
    found = _find_header(profile, rows)
    if found is None:
        return [], ["başlık satırı tanınamadı"]
    start, mapping = found
    items: list[dict[str, str | None]] = []
    problems: list[str] = []
    qty = profile.quantity_field
    for n, row in enumerate(rows[start + 1:], start=start + 2):
        if not any(c for c in row):
            continue
        if _TOTAL_ROW.match(_fold(next((c for c in row if c), ""))):
            continue
        cells = {role: (row[i] if i < len(row) else "") for i, role in mapping.items()}
        raw: dict[str, str | None] = {name: None for name in profile.field_names}
        code = cells.get("__kod", "").strip()
        if code:
            item = by_code.get(code.lower()) if by_code is not None else None
            if item is None:
                problems.append(f"satır {n}: kod katalogda yok")
                continue
            if _conflicts(profile, item, cells):
                problems.append(f"satır {n}: kod ile tablodaki ölçü/malzeme çelişiyor")
                continue
            for spec in profile.fields:
                if spec.in_catalog:
                    raw[spec.name] = _fmt(item.values.get(spec.name))
        elif strict:
            problems.append(f"satır {n}: taranmış ekte yalnız katalog koduyla sipariş okunur")
            continue
        else:
            got = False
            for name, cell in cells.items():
                if name in ("__kod",) or name == qty or not cell:
                    continue
                raw[name] = cell
                got = True
            if not got:
                problems.append(f"satır {n}: ürün bilgisi yok")
                continue
        if qty:
            cell = cells.get(qty, "")
            if cell and (_number(re.sub(r"[^\d.,]", "", cell)) is None or (strict and not re.fullmatch(r"\d+", cell))):
                problems.append(f"satır {n}: miktar okunamadı")
                continue
            raw[qty] = cell or None
        items.append(raw)
    if not items and not problems:
        problems.append("tabloda kalem yok")
    return items, problems


def read_attachments(email: Email, profile: Profile, catalog, ocr_engine=None) -> ReadResult | None:
    """Ekten kalem çıkarır. Mailde okunması gereken ek yoksa None. Her ek okunamazsa ya da bir satır emin değilse `reasons` dolu döner
    ve `items` BOŞTUR (hep ya da hiç)."""
    real = [a for a in email.attachments if not (a.inline and a.content_type.lower().startswith("image/") and 0 < a.size <= 20_000)]
    if not real:
        return None
    result = ReadResult(files=len(real))
    if len(real) > MAX_FILES:
        result.reasons.append("çok sayıda ek")
        return result
    by_code = None
    all_items = getattr(catalog, "all_items", None)
    if callable(all_items):
        by_code = {i.code.lower(): i for i in all_items()}
    collected: list[dict] = []
    for att in real:
        try:
            tables, via_ocr = read_tables(att, ocr_engine)
        except Unreadable as exc:
            result.reasons.append(f"{att.filename or 'ek'}: {exc}")
            continue
        best: tuple[list[dict], list[str]] | None = None
        for rows in tables:
            items, problems = _items_from_table(profile, catalog, rows, by_code, strict=via_ocr)
            if items and not problems:
                best = (items, [])
                break
            if best is None or (items and not best[0]):
                best = (items, problems)
        items, problems = best or ([], ["tablo yok"])
        if problems:
            result.reasons.extend(f"{att.filename or 'ek'}: {p}" for p in problems[:3])
        else:
            collected.extend(items)
    if len(collected) > MAX_ITEMS:
        result.reasons.append("kalem sayısı sınırı aşıldı")
    if not result.reasons:
        result.items = collected
    return result
