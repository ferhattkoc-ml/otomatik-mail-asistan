"""Takılabilir bağlayıcılar: ürünü ve stoğu firmanın kendi programından okumak.

Bir bağlayıcı, sunucudaki `connectors/` klasöründe duran **tek bir Python dosyasıdır**. Dosya şunu tanımlar:

    def create(options: Mapping[str, str]) -> object:
        ...  # `products()` ve/veya `stock()` olan bir nesne döndürür

- `products() -> Iterable[Mapping[str, object]]`: profilin katalog sütunlarıyla ürün satırları. Mevcut katalog
  kapısından geçer (doğrulama raporu, onay, sürüm, geri alma); seyrek çalışır.
- `stock() -> Mapping[str, float]`: ürün kodu -> satılabilir miktar. Ayrı stok katmanına yazılır
  (`stock_layer.py`); sık çalışır, sürüm açmaz.

İkisi de isteğe bağlıdır. Bağlayıcı yalnız **okur**; dış sisteme yazmaz.

Güvenlik: bağlayıcı dosyası sunucuya konulduğu için güvenilir koddur; panelden kod yüklenemez, yalnız adı seçilir.
Ad yalnız küçük harf/rakam/alt çizgi olabilir ve dosya yalnız bu klasörden yüklenir. Bağlayıcının hata mesajı
kullanıcıya iletilmez (içinde bağlantı bilgisi olabilir); yalnız hata türü gösterilir. Her çağrı zaman aşımına bağlıdır.
"""

from __future__ import annotations

import importlib.util
import json
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Iterable, Mapping, Protocol, TypeVar

from .catalog_sync import MAX_DB_ROWS, CatalogSync, SyncResult, rows_to_csv
from .db import epoch
from .settings_store import SecretsUnavailable
from .stock_layer import DEFAULT_MAX_AGE_MINUTES, StockRejected, StockStore

NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
CALL_TIMEOUT_SECONDS = 60.0
MIN_PRODUCTS_INTERVAL, MIN_STOCK_INTERVAL, MAX_INTERVAL = 15, 1, 10080  # dakika
MAX_OPTIONS = 20
MAX_OPTION_CHARS = 500
QUERY_OPTIONS = ("urun_sorgusu", "stok_sorgusu")  # sihirbazın ürettiği sorgular daha uzun olabilir
MAX_QUERY_CHARS = 4000
PASSWORD_OPTION = "parola"  # bağlayıcıya yalnız çalışma anında, şifreli depodan verilir; ayara yazılmaz
PREVIEW_ROWS = 10

T = TypeVar("T")


class ConnectorError(Exception):
    """Bağlayıcı yüklenemedi veya çalışırken hata verdi (kullanıcıya gösterilecek kısa mesaj)."""


class ProductConnector(Protocol):
    def products(self) -> Iterable[Mapping[str, object]]: ...


class StockConnector(Protocol):
    def stock(self) -> Mapping[str, float]: ...


# --- yükleme ----------------------------------------------------------------------------------

def list_connectors(directory: Path) -> list[str]:
    if not directory.is_dir():
        return []
    return sorted(p.stem for p in directory.glob("*.py") if NAME_RE.match(p.stem))


def load_connector(directory: Path, name: str, options: Mapping[str, str]) -> object:
    if not NAME_RE.match(name):
        raise ConnectorError("bağlayıcı adı geçersiz")
    base = directory.resolve()
    path = (base / f"{name}.py").resolve()
    if path.parent != base or not path.is_file():
        raise ConnectorError("bağlayıcı bulunamadı")
    spec = importlib.util.spec_from_file_location(f"posta_connector_{name}", path)
    if spec is None or spec.loader is None:
        raise ConnectorError("bağlayıcı yüklenemedi")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # bağlayıcı kodu güvenilir ama hatalı olabilir
        raise ConnectorError(f"bağlayıcı yüklenemedi ({type(exc).__name__})") from None
    create = getattr(module, "create", None)
    if not callable(create):
        raise ConnectorError("bağlayıcıda create(options) işlevi yok")
    try:
        connector = create(dict(options))
    except Exception as exc:
        raise ConnectorError(f"bağlayıcı kurulamadı ({type(exc).__name__})") from None
    if not (callable(getattr(connector, "products", None)) or callable(getattr(connector, "stock", None))
            or callable(getattr(connector, "schema", None))):
        raise ConnectorError("bağlayıcıda products(), stock() veya schema() yok")
    return connector


def supports_products(connector: object) -> bool:
    return callable(getattr(connector, "products", None))


def supports_stock(connector: object) -> bool:
    return callable(getattr(connector, "stock", None))


def supports_schema(connector: object) -> bool:
    return callable(getattr(connector, "schema", None))


def ensure_data(connector: object) -> None:
    """Kaydetmeden ve çalıştırmadan önce: bağlayıcı en az bir şey (ürün veya stok) vermeli."""
    if not (supports_products(connector) or supports_stock(connector)):
        raise ConnectorError("ürün veya stok sorgusu girilmemiş")


def read_schema(connector: object, timeout: float = CALL_TIMEOUT_SECONDS) -> list[dict[str, object]]:
    if not supports_schema(connector):
        raise ConnectorError("bu bağlayıcı tablo listelemeyi desteklemiyor")
    return _call(lambda: list(connector.schema()), "tablo listesi okuma", timeout)  # type: ignore[attr-defined]


# --- okuma ------------------------------------------------------------------------------------

def _call(fn: Callable[[], T], what: str, timeout: float = CALL_TIMEOUT_SECONDS) -> T:
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(fn)
    try:
        return future.result(timeout=timeout)
    except FutureTimeout:
        raise ConnectorError(f"{what} zaman aşımına uğradı") from None
    except Exception as exc:
        raise ConnectorError(f"{what} hata verdi ({type(exc).__name__})") from None
    finally:
        pool.shutdown(wait=False)  # takılan çağrı beklenmez


def read_products(connector: object, columns: list[str], timeout: float = CALL_TIMEOUT_SECONDS) -> bytes:
    if not supports_products(connector):
        raise ConnectorError("bağlayıcı ürün vermiyor")

    def fetch() -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        for row in connector.products():  # type: ignore[attr-defined]
            rows.append(dict(row))
            if len(rows) > MAX_DB_ROWS:
                raise ValueError("çok fazla satır")
        return rows

    rows = _call(fetch, "ürün okuma", timeout)
    return rows_to_csv(columns, rows)


def read_stock(connector: object, timeout: float = CALL_TIMEOUT_SECONDS) -> dict[str, float]:
    if not supports_stock(connector):
        raise ConnectorError("bağlayıcı stok vermiyor")
    raw = _call(lambda: dict(connector.stock()), "stok okuma", timeout)  # type: ignore[attr-defined]
    out: dict[str, float] = {}
    for code, qty in raw.items():
        out[str(code)] = float(qty) if isinstance(qty, Decimal) else qty  # type: ignore[assignment]
    return out


# --- ayar ve zamanlama ------------------------------------------------------------------------

@dataclass(frozen=True)
class ConnectorConfig:
    name: str
    options: dict[str, str]
    products_every: int = 60      # dakika
    stock_every: int = 5          # dakika
    stock_max_age: int = DEFAULT_MAX_AGE_MINUTES
    auto_apply: bool = False

    @classmethod
    def parse(cls, raw: Mapping[str, object]) -> "ConnectorConfig":
        name = str(raw.get("name", ""))
        if not NAME_RE.match(name):
            raise ValueError("bağlayıcı adı geçersiz")
        options_raw = raw.get("options") or {}
        if not isinstance(options_raw, dict) or len(options_raw) > MAX_OPTIONS:
            raise ValueError("seçenekler geçersiz")
        options: dict[str, str] = {}
        for k, v in options_raw.items():
            if not re.match(r"^[a-z][a-z0-9_]{0,39}$", str(k)) or len(str(v)) > (MAX_QUERY_CHARS if str(k) in QUERY_OPTIONS else MAX_OPTION_CHARS):
                raise ValueError("seçenekler geçersiz")
            if str(k) == PASSWORD_OPTION:
                raise ValueError("parola ayara yazılamaz; panelden girin (şifreli saklanır) veya parola_ortam kullanın")
            options[str(k)] = str(v)
        def number(key: str, default: int) -> int:
            value = raw.get(key)
            return default if value is None else int(value)  # 0 varsayılana dönmez; aralık denetimi onu reddeder

        products_every, stock_every, stock_max_age = number("products_every", 60), number("stock_every", 5), number("stock_max_age", DEFAULT_MAX_AGE_MINUTES)
        if not MIN_PRODUCTS_INTERVAL <= products_every <= MAX_INTERVAL:
            raise ValueError(f"ürün aralığı {MIN_PRODUCTS_INTERVAL}-{MAX_INTERVAL} dakika olmalı")
        if not MIN_STOCK_INTERVAL <= stock_every <= MAX_INTERVAL:
            raise ValueError(f"stok aralığı {MIN_STOCK_INTERVAL}-{MAX_INTERVAL} dakika olmalı")
        if stock_max_age < stock_every:
            raise ValueError("stok geçerlilik süresi, stok çekme aralığından kısa olamaz")
        return cls(name, options, products_every, stock_every, stock_max_age, bool(raw.get("auto_apply", False)))

    def dump(self) -> dict[str, object]:
        return {
            "name": self.name, "options": self.options, "products_every": self.products_every,
            "stock_every": self.stock_every, "stock_max_age": self.stock_max_age, "auto_apply": self.auto_apply,
        }


class ConnectorService:
    """Ayar + bağlayıcı + kapılar. Çalıştırıcı ve panel aynısını kullanır."""

    def __init__(self, settings, catalog_gate: CatalogSync, stock: StockStore, directory: Path, columns: list[str]) -> None:
        self.settings, self.gate, self.stock, self.directory, self.columns = settings, catalog_gate, stock, directory, columns

    # ayar
    def config(self) -> ConnectorConfig | None:
        raw = self.settings.get("connector", "")
        return ConnectorConfig.parse(json.loads(raw)) if raw else None

    def set_config(self, config: ConnectorConfig | None) -> None:
        self.settings.put("connector", json.dumps(config.dump(), ensure_ascii=False) if config else "")

    # durum
    def state(self) -> dict[str, object]:
        raw = self.settings.get("connector_state", "")
        return json.loads(raw) if raw else {}

    def _record(self, part: str, now: datetime, status: str, note: str) -> None:
        state = self.state()
        state[part] = {"at": epoch(now), "status": status, "note": note}
        self.settings.put("connector_state", json.dumps(state, ensure_ascii=False))

    def runtime_options(self, config: ConnectorConfig) -> dict[str, str]:
        """Ayardaki seçenekler + (varsa) şifreli saklanan parola. Parola yalnız bellekte, bağlayıcıya verilmek üzere birleşir."""
        options = dict(config.options)
        try:
            secret = self.settings.connector_secret() if self.settings.connector_secret_set() else None
        except SecretsUnavailable:
            raise ConnectorError("kayıtlı bağlantı parolası çözülemedi") from None
        if secret:
            options[PASSWORD_OPTION] = secret
        return options

    # çalıştırma
    def run_stock(self, now: datetime) -> tuple[str, str]:
        config = self.config()
        if config is None:
            return "hata", "bağlayıcı ayarlanmamış"
        self.settings.put("connector_stock_last_run", str(epoch(now)))
        try:
            connector = load_connector(self.directory, config.name, self.runtime_options(config))
            levels = read_stock(connector)
            applied = self.stock.replace(levels, now)
        except (ConnectorError, StockRejected) as exc:
            self._record("stock", now, "hata", str(exc))
            return "hata", str(exc)
        note = f"{applied.codes} ürün, {applied.in_stock} tanesi stokta"
        self._record("stock", now, "uygulandi", note)
        return "uygulandi", note

    def run_products(self, now: datetime, actor: str | None = None) -> SyncResult:
        config = self.config()
        if config is None:
            return SyncResult("hata", "bağlayıcı ayarlanmamış")
        self.settings.put("connector_products_last_run", str(epoch(now)))
        try:
            connector = load_connector(self.directory, config.name, self.runtime_options(config))
            data = read_products(connector, self.columns)
        except ConnectorError as exc:
            self._record("products", now, "hata", str(exc))
            return SyncResult("hata", str(exc))
        result = self.gate.ingest(data, actor or f"bağlayıcı:{config.name}", now, auto_apply=config.auto_apply)
        self._record("products", now, result.status, result.note)
        return result

    def _due(self, key: str, minutes: int, now: datetime) -> bool:
        last = self.settings.get(key, "")
        return not (last.isdigit() and epoch(now) - int(last) < minutes * 60)

    def run_if_due(self, now: datetime) -> None:
        config = self.config()
        if config is None:
            return
        try:
            connector = load_connector(self.directory, config.name, self.runtime_options(config))
        except ConnectorError as exc:
            self._record("load", now, "hata", str(exc))
            return
        if supports_products(connector) and self._due("connector_products_last_run", config.products_every, now):
            self.run_products(now)
        if supports_stock(connector) and self._due("connector_stock_last_run", config.stock_every, now):
            self.run_stock(now)


def preview(connector: object, columns: list[str], timeout: float = CALL_TIMEOUT_SECONDS) -> dict[str, object]:
    """Bağlayıcıyı dener, ilk satırları ve sütun eşleşmesini döndürür; hiçbir şey kaydetmez.

    Ürünlerde: bağlayıcının döndürdüğü sütunlardan hangileri katalog sütunuyla eşleşti, hangi katalog sütunu boş kaldı,
    hangi sütunlar kullanılmadı. (Eşleme sorgudaki sütun adlarıyla yapılır: `fiyat AS birim_fiyat` gibi.)
    """
    out: dict[str, object] = {}
    lowered = {c.lower(): c for c in columns}
    if supports_products(connector):
        def fetch() -> dict[str, object]:
            rows: list[dict[str, object]] = []
            sample: list[dict[str, object]] = []
            returned: list[str] = []
            filled: dict[str, int] = {}
            for row in connector.products():  # type: ignore[attr-defined]
                clean = {str(k).strip().lower(): v for k, v in dict(row).items()}
                if not rows:
                    returned = list(clean)
                rows.append({})  # yalnız sayım; bellekte tutmayız
                if len(rows) > MAX_DB_ROWS:
                    raise ValueError("çok fazla satır")
                for key, value in clean.items():
                    if key in lowered and value not in (None, ""):
                        filled[key] = filled.get(key, 0) + 1
                if len(sample) < PREVIEW_ROWS:
                    sample.append({lowered[k]: ("" if clean.get(k) is None else str(clean.get(k))) for k in lowered})
            total = len(rows)
            return {
                "total": total, "sample": sample,
                "matched": [lowered[k] for k in returned if k in lowered],
                "unused": [k for k in returned if k not in lowered],
                "empty": [c for c in columns if total and filled.get(c.lower(), 0) == 0],
            }
        out["products"] = _call(fetch, "ürün okuma", timeout)
    if supports_stock(connector):
        levels = read_stock(connector, timeout)
        out["stock"] = {
            "total": len(levels), "in_stock": sum(1 for q in levels.values() if q > 0),
            "sample": [{"code": k, "quantity": v} for k, v in list(levels.items())[:PREVIEW_ROWS]],
        }
    return out


__all__ = [
    "PASSWORD_OPTION", "preview",
    "ConnectorConfig", "ConnectorError", "ConnectorService", "ensure_data", "read_schema", "supports_schema", "list_connectors", "load_connector",
    "read_products", "read_stock", "supports_products", "supports_stock",
]
