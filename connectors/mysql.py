"""MySQL bağlayıcısı: ürünü ve stoğu firmanın kendi MySQL veritabanından okur (MySQL 5.7.8 ve sonrası; MariaDB desteklenmez).

Kurulum:  pip install "posta-asistan[mysql]"   (Docker'da: docker build --build-arg EKLER=api,mysql ...)

Seçenekler (hepsi küçük harf; değerler en çok 500 karakter):
    host            veritabanı adresi (zorunlu)
    port            varsayılan 3306
    veritabani      veritabanı adı (zorunlu)
    kullanici       kullanıcı adı (zorunlu) — yalnız SELECT yetkisi olan bir kullanıcı verin
    parola_ortam    parolanın okunacağı ORTAM DEĞİŞKENİNİN adı (parolanın kendisi değil; ayara parola yazılmaz).
                    Panelden girilen parola şifreli saklanır ve çalışma anında `parola` seçeneği olarak verilir; elle `parola` yazılmaz.
    sslmode         disable | require | verify-ca | verify-full
                    (adres bu bilgisayarın dışındaysa en az "require" gerekir; varsayılan: yerel için disable, diğerleri için require)
    ssl_ca          verify-ca ve verify-full için sunucudaki CA sertifikası dosyasının yolu
    urun_sorgusu    tek bir SELECT: profilin katalog sütun adlarıyla ürün satırları döndürür (isteğe bağlı)
    stok_sorgusu    tek bir SELECT: tam iki sütun döndürür — ürün kodu, satılabilir miktar (isteğe bağlı)

Sihirbaz sorguları kendisi üretir; elle yazmak isteyene açıktır. Kaydetmek için en az biri gerekir. Örnek stok sorgusu (depodaki miktardan rezerve düşülür):
    SELECT kod, SUM(eldeki - rezerve) FROM depo_stok GROUP BY kod

Güvenlik: oturum salt okunur açılır (veritabanı yazmayı reddeder), sorgu zaman aşımı ve satır sınırı vardır, `INTO OUTFILE`/`DUMPFILE`
reddedilir, adres denetlenir (link-local, çok noktaya yayın ve ayrılmış adresler reddedilir) ve denetlenen IP'ye bağlanılır
(verify-full'da sertifika kimliği doğrular, bu yüzden ad kullanılır). Hata iletisi (içinde bağlantı bilgisi olabilir) iletilmez;
hata türü anlamlı adlarla gösterilir (örn. SorguHatasi).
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
READ_TIMEOUT_SECONDS = 60
BATCH = 1000
_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.$-]{1,64}$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SELECT_RE = re.compile(r"^(select|with)\b", re.IGNORECASE)
_INTO_FILE_RE = re.compile(r"\binto\s+(outfile|dumpfile)\b", re.IGNORECASE)
_SSL_MODES = ("disable", "require", "verify-ca", "verify-full")
_SSL_REMOTE_OK = ("require", "verify-ca", "verify-full")
_SCHEMA_SQL = (
    "SELECT table_name AS t, column_name AS c, data_type AS d FROM information_schema.columns "
    "WHERE table_schema = DATABASE() ORDER BY table_name, ordinal_position LIMIT 20000"
)


class AyarHatasi(Exception):
    """Seçenekler eksik ya da geçersiz."""


class SorguHatasi(Exception):
    """Sorgu tek bir SELECT değil ya da beklenen sütunları vermiyor."""


class AdresReddedildi(Exception):
    """Adres güvenli değil (link-local, çok noktaya yayın, ayrılmış) ya da çözülemedi."""


class SurucuYok(Exception):
    """pymysql kurulu değil: pip install "posta-asistan[mysql]"."""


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
    """Adresi çözer, hepsini denetler, bağlanılacak IP'yi döndürür."""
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
    """Sorgunun tek bir SELECT/WITH olduğunu denetler. Asıl güvence salt okunur oturum ve SELECT yetkisidir."""
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise SorguHatasi("sorgu boş")
    if ";" in text:
        raise SorguHatasi("sorgu tek bir SELECT olmalı")
    if not _SELECT_RE.match(text):
        raise SorguHatasi("sorgu SELECT ile başlamalı")
    if _INTO_FILE_RE.search(text):
        raise SorguHatasi("INTO OUTFILE/DUMPFILE kullanılamaz")
    return text


def _deger(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    return value


class MysqlBaglayici:
    def __init__(self, options: Mapping[str, str]) -> None:
        self.host = options.get("host", "").strip()
        self.dbname = options.get("veritabani", "").strip()
        self.user = options.get("kullanici", "").strip()
        if not _HOST_RE.match(self.host):
            raise AyarHatasi("host geçersiz")
        if not _NAME_RE.match(self.dbname) or not _NAME_RE.match(self.user):
            raise AyarHatasi("veritabani veya kullanici geçersiz")
        try:
            self.port = int(options.get("port", "3306") or 3306)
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
        self.ssl_ca = options.get("ssl_ca", "").strip()
        if self.sslmode in ("verify-ca", "verify-full") and not self.ssl_ca:
            raise AyarHatasi("verify-ca ve verify-full için ssl_ca gerekli")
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
            import pymysql
            import pymysql.cursors
        except ImportError:
            raise SurucuYok("pymysql kurulu değil") from None
        ip = guvenli_adres(self.host)
        local = _yerel_mi(ip)
        sslmode = self.sslmode or ("disable" if local else "require")
        if not local and sslmode not in _SSL_REMOTE_OK:
            raise AyarHatasi("bu bilgisayarın dışındaki adres için sslmode en az require olmalı")
        password = self._password or (os.environ.get(self.password_env) if self.password_env else None)
        if self.password_env and not password:
            raise AyarHatasi("parola ortam değişkeni boş veya tanımsız")
        kwargs: dict[str, object] = {}
        if sslmode == "require":
            kwargs["ssl"] = {"check_hostname": False}  # şifreli, sertifika doğrulanmaz
        elif sslmode in ("verify-ca", "verify-full"):
            kwargs["ssl"] = {"ca": self.ssl_ca, "check_hostname": sslmode == "verify-full"}
        # verify-full'da kimliği sertifika doğrular; bu yüzden ad kullanılır. Diğer kiplerde denetlenen IP'ye bağlanılır.
        target = self.host if sslmode == "verify-full" else ip
        conn = pymysql.connect(
            host=target, port=self.port, user=self.user, password=password, database=self.dbname, charset="utf8mb4",
            connect_timeout=CONNECT_TIMEOUT_SECONDS, read_timeout=READ_TIMEOUT_SECONDS, write_timeout=READ_TIMEOUT_SECONDS,
            cursorclass=pymysql.cursors.SSCursor,
            **kwargs,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SET SESSION TRANSACTION READ ONLY")
                cur.execute(f"SET SESSION max_execution_time={int(STATEMENT_TIMEOUT_MS)}")
        except Exception:
            conn.close()
            raise
        return conn

    def _rows(self, sql: str) -> Iterator[tuple[list[str], tuple]]:
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
                columns = [d[0] for d in cur.description or []]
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

    dialect = "mysql"

    def schema(self) -> list[dict[str, object]]:
        """Okunabilir tablo ve sütunlar (sihirbaz için); yalnız bağlı veritabanı; en çok 300 tablo."""
        tables: dict[str, dict[str, object]] = {}
        for _, row in self._rows(_SCHEMA_SQL):
            table, column, kind = (v.decode("utf-8", errors="replace") if isinstance(v, bytes) else str(v) for v in row)
            entry = tables.setdefault(table, {"key": table, "schema": None, "table": table, "columns": []})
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


def create(options: Mapping[str, str]) -> MysqlBaglayici:
    return MysqlBaglayici(options)
