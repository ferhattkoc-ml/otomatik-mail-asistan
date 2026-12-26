"""PostgreSQL bağlayıcısı: ürünü ve stoğu firmanın kendi PostgreSQL veritabanından okur.

Kurulum:  pip install "posta-asistan[postgres]"   (Docker'da: docker build --build-arg EKLER=api,postgres ...)

Seçenekler (hepsi küçük harf; değerler en çok 500 karakter):
    host            veritabanı adresi (zorunlu)
    port            varsayılan 5432
    veritabani      veritabanı adı (zorunlu)
    kullanici       kullanıcı adı (zorunlu) — yalnız SELECT yetkisi olan bir kullanıcı verin
    parola_ortam    parolanın okunacağı ORTAM DEĞİŞKENİNİN adı (parolanın kendisi değil; ayara parola yazılmaz).
                    Panelden girilen parola şifreli saklanır ve çalışma anında `parola` seçeneği olarak verilir; elle `parola` yazılmaz.
    sslmode         disable | prefer | require | verify-ca | verify-full
                    (adres bu bilgisayarın dışındaysa en az "require" gerekir; varsayılan: yerel için prefer, diğerleri için require)
    urun_sorgusu    tek bir SELECT: profilin katalog sütun adlarıyla ürün satırları döndürür (isteğe bağlı)
    stok_sorgusu    tek bir SELECT: tam iki sütun döndürür — ürün kodu, satılabilir miktar (isteğe bağlı)

Sihirbaz sorguları kendisi üretir; elle yazmak isteyene açıktır. Kaydetmek için en az biri gerekir. Örnek stok sorgusu (depodaki miktardan rezerve düşülür):
    SELECT kod, SUM(eldeki - rezerve) FROM depo_stok GROUP BY kod

Güvenlik: bağlantı salt okunur işlemle açılır (veritabanı yazmayı reddeder), sorgu zaman aşımı ve satır sınırı vardır,
adres denetlenir (link-local, çok noktaya yayın ve ayrılmış adresler reddedilir) ve denetlenen IP'ye bağlanılır.
Hata türleri anlamlı adlarla gösterilir (örn. SorguHatasi); hata iletisi (içinde bağlantı bilgisi olabilir) iletilmez.
"""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from datetime import date, datetime
from decimal import Decimal
from typing import Iterator, Mapping

MAX_ROWS = 100_000
CONNECT_TIMEOUT_SECONDS = 10
STATEMENT_TIMEOUT_MS = 30_000
BATCH = 1000
_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.$-]{1,63}$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SELECT_RE = re.compile(r"^(select|with)\b", re.IGNORECASE)
_SSL_MODES = ("disable", "prefer", "require", "verify-ca", "verify-full")
_SSL_REMOTE_OK = ("require", "verify-ca", "verify-full")
_SCHEMA_SQL = (
    "SELECT table_schema, table_name, column_name, data_type FROM information_schema.columns "
    "WHERE table_schema NOT IN ('pg_catalog', 'information_schema', 'pg_toast') "
    "ORDER BY table_schema, table_name, ordinal_position LIMIT 20000"
)


class AyarHatasi(Exception):
    """Seçenekler eksik ya da geçersiz."""


class SorguHatasi(Exception):
    """Sorgu tek bir SELECT değil ya da beklenen sütunları vermiyor."""


class AdresReddedildi(Exception):
    """Adres güvenli değil (link-local, çok noktaya yayın, ayrılmış) ya da çözülemedi."""


class SurucuYok(Exception):
    """psycopg kurulu değil: pip install "posta-asistan[postgres]"."""


class StokVerisiGecersiz(Exception):
    """Stok sorgusu aynı ürün kodunu birden çok kez veya sayı olmayan miktar verdi."""


class SatirSiniriAsildi(Exception):
    """Sorgu izin verilen satır sayısından fazlasını döndürdü."""


def _cozumle(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except OSError:
        raise AdresReddedildi("adres çözülemedi") from None
    return sorted({str(info[4][0]) for info in infos})


def guvenli_adres(host: str, resolve=None) -> str:
    """Adresi çözer, hepsini denetler, bağlanılacak IP'yi döndürür (DNS ile kandırılmayı önlemek için bağlantı bu IP'ye yapılır)."""
    ips = (resolve or _cozumle)(host)
    if not ips:
        raise AdresReddedildi("adres çözülemedi")
    for raw in ips:
        addr = ipaddress.ip_address(raw.split("%")[0])
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
            addr = addr.ipv4_mapped
        if addr.is_loopback:
            continue  # ::1 Python'da "ayrılmış" sayılır; yerel veritabanı meşrudur
        if addr.is_link_local or addr.is_multicast or addr.is_unspecified or addr.is_reserved:
            raise AdresReddedildi("bu adrese bağlanılamaz")
    return ips[0]


def _yerel_mi(ip: str) -> bool:
    return ipaddress.ip_address(ip.split("%")[0]).is_loopback


def tek_select(sql: str) -> str:
    """Sorgunun tek bir SELECT/WITH olduğunu denetler. Asıl güvence salt okunur bağlantıdır; bu, hatayı erken ve anlaşılır yakalar."""
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise SorguHatasi("sorgu boş")
    if ";" in text:
        raise SorguHatasi("sorgu tek bir SELECT olmalı")
    if not _SELECT_RE.match(text):
        raise SorguHatasi("sorgu SELECT ile başlamalı")
    return text


def _deger(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


class PostgresBaglayici:
    def __init__(self, options: Mapping[str, str]) -> None:
        self.host = options.get("host", "").strip()
        self.dbname = options.get("veritabani", "").strip()
        self.user = options.get("kullanici", "").strip()
        if not _HOST_RE.match(self.host):
            raise AyarHatasi("host geçersiz")
        if not _NAME_RE.match(self.dbname) or not _NAME_RE.match(self.user):
            raise AyarHatasi("veritabani veya kullanici geçersiz")
        try:
            self.port = int(options.get("port", "5432") or 5432)
        except ValueError:
            raise AyarHatasi("port geçersiz") from None
        if not 1 <= self.port <= 65535:
            raise AyarHatasi("port geçersiz")
        self._password = options.get("parola") or ""  # panelde girilen parola: şifreli depodan çalışma anında verilir, ayara yazılmaz
        self.password_env = options.get("parola_ortam", "").strip()
        if self.password_env and not _ENV_RE.match(self.password_env):
            raise AyarHatasi("parola_ortam bir ortam değişkeni adı olmalı")
        self.sslmode = options.get("sslmode", "").strip()
        if self.sslmode and self.sslmode not in _SSL_MODES:
            raise AyarHatasi("sslmode geçersiz")
        self._products_sql = tek_select(options["urun_sorgusu"]) if options.get("urun_sorgusu", "").strip() else ""
        self._stock_sql = tek_select(options["stok_sorgusu"]) if options.get("stok_sorgusu", "").strip() else ""
        # Sorgusuz kurulabilir: yalnız tablo listeleme (schema) için. Kaydederken ve çalıştırırken en az bir sorgu aranır.
        # Yalnız tanımlı sorgunun yöntemi var: çalıştırıcı hangisinin çekileceğini buna göre seçer.
        if not self._products_sql:
            self.products = None  # type: ignore[assignment]
        if not self._stock_sql:
            self.stock = None  # type: ignore[assignment]

    def _connect(self):
        try:
            import psycopg
        except ImportError:
            raise SurucuYok("psycopg kurulu değil") from None
        ip = guvenli_adres(self.host)
        local = _yerel_mi(ip)
        sslmode = self.sslmode or ("prefer" if local else "require")
        if not local and sslmode not in _SSL_REMOTE_OK:
            raise AyarHatasi("bu bilgisayarın dışındaki adres için sslmode en az require olmalı")
        password = self._password or (os.environ.get(self.password_env) if self.password_env else None)
        if self.password_env and not password:
            raise AyarHatasi("parola ortam değişkeni boş veya tanımsız")
        conn = psycopg.connect(
            host=self.host, hostaddr=ip, port=self.port, dbname=self.dbname, user=self.user, password=password,
            sslmode=sslmode, connect_timeout=CONNECT_TIMEOUT_SECONDS, application_name="posta-asistan",
            options=f"-c statement_timeout={STATEMENT_TIMEOUT_MS} -c default_transaction_read_only=on -c idle_in_transaction_session_timeout=60000",
        )
        conn.read_only = True
        return conn

    def _rows(self, sql: str) -> Iterator[tuple[list[str], tuple]]:
        conn = self._connect()
        try:
            with conn.cursor(name="posta_okuma") as cur:
                cur.itersize = BATCH
                cur.execute(sql)
                columns = [d.name for d in cur.description or []]
                count = 0
                while True:
                    batch = cur.fetchmany(BATCH)
                    if not batch:
                        return
                    for row in batch:
                        count += 1
                        if count > MAX_ROWS:
                            raise SatirSiniriAsildi("satır sınırı aşıldı")
                        yield columns, row
        finally:
            conn.close()

    dialect = "postgres"

    def schema(self) -> list[dict[str, object]]:
        """Okunabilir tablo ve sütunlar (sihirbaz için). Sistem şemaları hariç; en çok 300 tablo."""
        tables: dict[str, dict[str, object]] = {}
        for _, row in self._rows(_SCHEMA_SQL):
            schema, table, column, kind = (str(v) for v in row)
            key = table if schema == "public" else f"{schema}.{table}"
            entry = tables.setdefault(key, {"key": key, "schema": schema, "table": table, "columns": []})
            entry["columns"].append({"name": column, "type": kind})  # type: ignore[union-attr]
        return list(tables.values())[:300]

    def products(self) -> Iterator[Mapping[str, object]]:
        for columns, row in self._rows(self._products_sql):
            yield {name: _deger(value) for name, value in zip(columns, row)}

    def stock(self) -> Mapping[str, float]:
        out: dict[str, float] = {}
        for columns, row in self._rows(self._stock_sql):
            if len(columns) != 2:
                raise SorguHatasi("stok sorgusu tam iki sütun vermeli: ürün kodu, miktar")
            code, qty = str(row[0]).strip(), row[1]
            if not code or code in out:
                raise StokVerisiGecersiz("ürün kodu boş veya tekrarlı")
            try:
                value = 0.0 if qty is None else float(qty)
            except (TypeError, ValueError):
                raise StokVerisiGecersiz("miktar sayı değil") from None
            out[code] = max(0.0, value)  # negatif satılabilir stok (fazla rezerve) müşteriye "yok" olarak yansır
        return out


def create(options: Mapping[str, str]) -> PostgresBaglayici:
    return PostgresBaglayici(options)
