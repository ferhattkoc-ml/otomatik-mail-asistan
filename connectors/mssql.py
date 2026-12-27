"""SQL Server bağlayıcısı: ürünü ve stoğu firmanın kendi Microsoft SQL Server veritabanından okur (SQL Server 2012 ve sonrası).

Logo, Mikro, Netsis gibi programların çoğu SQL Server üstünde çalışır; bu bağlayıcı onların veritabanına doğrudan bağlanır.

Kurulum:  pip install "posta-asistan[mssql]"   (Docker'da: docker build --build-arg EKLER=api,mssql ...)
Sürücü pymssql'dir (FreeTDS dahil, ayrıca ODBC sürücüsü kurmak gerekmez).

Seçenekler (hepsi küçük harf; değerler en çok 500 karakter):
    host            veritabanı adresi (zorunlu). Adlandırılmış örnek (SERVER\\ORNEK) desteklenmez; örneğin portunu yazın.
    port            varsayılan 1433
    veritabani      veritabanı adı (zorunlu)
    kullanici       kullanıcı adı (zorunlu) — yalnız SELECT yetkisi olan bir SQL girişi verin (Windows kimlik doğrulaması desteklenmez)
    parola_ortam    parolanın okunacağı ORTAM DEĞİŞKENİNİN adı (parolanın kendisi değil; ayara parola yazılmaz).
                    Panelden girilen parola şifreli saklanır ve çalışma anında `parola` seçeneği olarak verilir; elle `parola` yazılmaz.
    sslmode         disable | require
                    (adres bu bilgisayarın dışındaysa "require" gerekir; varsayılan: yerel için disable, diğerleri için require).
                    verify-ca / verify-full bu bağlayıcıda YOKTUR: sürücü sertifika yetkilisi dosyası alamaz, "require" şifreler
                    ama sunucunun kimliğini doğrulamaz. Bunu bilerek kullanın.
    urun_sorgusu    tek bir SELECT: profilin katalog sütun adlarıyla ürün satırları döndürür (isteğe bağlı)
    stok_sorgusu    tek bir SELECT: tam iki sütun döndürür — ürün kodu, satılabilir miktar (isteğe bağlı)

Sihirbaz sorguları kendisi üretir; elle yazmak isteyene açıktır (birden çok tabloyu birleştirmek gerekiyorsa elle yazılır).
Kaydetmek için en az biri gerekir. Örnek stok sorgusu (depodaki miktardan rezerve düşülür):
    SELECT kod, SUM(eldeki - rezerve) FROM dbo.depo_stok GROUP BY kod

Güvenlik: SQL Server'da MySQL/PostgreSQL gibi "salt okunur oturum" yoktur; asıl güvence yalnız SELECT yetkili kullanıcıdır
(db_datareader rolü yeter). Ek olarak sorgu tek bir SELECT/WITH olmalı; `INTO`, `OPENROWSET`, `OPENQUERY`, `OPENDATASOURCE`,
`EXEC`, `INSERT/UPDATE/DELETE/MERGE`, `DROP/ALTER/CREATE/TRUNCATE`, `WAITFOR` gibi ifadeler (yorum ve metin içindeki sözcükler sayılmaz) reddedilir. Sorgu zaman aşımı, kilit bekleme sınırı ve satır sınırı vardır; adres denetlenir
(link-local, çok noktaya yayın ve ayrılmış adresler reddedilir) ve denetlenen IP'ye bağlanılır. Hata iletisi (içinde bağlantı bilgisi
olabilir) iletilmez; hata türü anlamlı adlarla gösterilir (örn. SorguHatasi).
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
QUERY_TIMEOUT_SECONDS = 30
LOCK_TIMEOUT_MS = 10_000
BATCH = 1000
_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]{1,253}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9_.$-]{1,128}$")
_ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_SELECT_RE = re.compile(r"^(select|with)\b", re.IGNORECASE)
_FORBIDDEN_RE = re.compile(
    r"\b(into|openrowset|openquery|opendatasource|exec|execute|insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|backup|restore|shutdown|waitfor)\b",
    re.IGNORECASE,
)
_SSL_MODES = ("disable", "require")
_SCHEMA_SQL = (
    "SELECT TOP 20000 table_schema, table_name, column_name, data_type FROM information_schema.columns "
    "WHERE table_schema NOT IN ('INFORMATION_SCHEMA', 'sys') ORDER BY table_schema, table_name, ordinal_position"
)


class AyarHatasi(Exception):
    """Seçenekler eksik ya da geçersiz."""


class SorguHatasi(Exception):
    """Sorgu tek bir SELECT değil, yasak bir ifade içeriyor ya da beklenen sütunları vermiyor."""


class AdresReddedildi(Exception):
    """Adres güvenli değil (link-local, çok noktaya yayın, ayrılmış) ya da çözülemedi."""


class SurucuYok(Exception):
    """pymssql kurulu değil: pip install "posta-asistan[mssql]"."""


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


def _yorumsuz(sql: str) -> str:
    """Tırnak içindeki metni ve yorumları boşlukla değiştirir: yasak sözcük denetimi metin değerlerine takılmasın, yorumla gizlenmesin."""
    out: list[str] = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            out.append(" ")
            i = j + 1
        elif sql.startswith("--", i):
            j = sql.find("\n", i)
            i = n if j < 0 else j
            out.append(" ")
        elif sql.startswith("/*", i):
            j = sql.find("*/", i + 2)
            i = n if j < 0 else j + 2
            out.append(" ")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def tek_select(sql: str) -> str:
    """Sorgunun tek bir SELECT/WITH olduğunu ve yasak ifade içermediğini denetler. Asıl güvence SELECT yetkili kullanıcıdır."""
    text = (sql or "").strip().rstrip(";").strip()
    if not text:
        raise SorguHatasi("sorgu boş")
    bare = _yorumsuz(text)
    if ";" in bare:
        raise SorguHatasi("sorgu tek bir SELECT olmalı")
    if not _SELECT_RE.match(bare.strip()):
        raise SorguHatasi("sorgu SELECT ile başlamalı")
    # Köşeli parantezli adlar ([into]) yasak sözcük sayılmaz.
    if _FORBIDDEN_RE.search(re.sub(r"\[[^\]]*\]", " ", bare)):
        raise SorguHatasi("yalnız okuyan bir SELECT yazın (INTO, OPENROWSET, EXEC, INSERT/UPDATE/DELETE vb. kullanılamaz)")
    return text


def _deger(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    return value


class MssqlBaglayici:
    def __init__(self, options: Mapping[str, str]) -> None:
        self.host = options.get("host", "").strip()
        self.dbname = options.get("veritabani", "").strip()
        self.user = options.get("kullanici", "").strip()
        if not _HOST_RE.match(self.host):
            raise AyarHatasi("host geçersiz")
        if not _NAME_RE.match(self.dbname) or not _NAME_RE.match(self.user):
            raise AyarHatasi("veritabani veya kullanici geçersiz")
        try:
            self.port = int(options.get("port", "1433") or 1433)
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
            raise AyarHatasi("sslmode yalnız disable veya require olabilir (bu bağlayıcıda sertifika doğrulaması yok)")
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
            import pymssql
        except ImportError:
            raise SurucuYok("pymssql kurulu değil") from None
        ip = guvenli_adres(self.host)
        local = _yerel_mi(ip)
        sslmode = self.sslmode or ("disable" if local else "require")
        if not local and sslmode != "require":
            raise AyarHatasi("bu bilgisayarın dışındaki adres için sslmode require olmalı")
        password = self._password or (os.environ.get(self.password_env) if self.password_env else None)
        if self.password_env and not password:
            raise AyarHatasi("parola ortam değişkeni boş veya tanımsız")
        conn = pymssql.connect(
            server=ip, port=str(self.port), user=self.user, password=password or "", database=self.dbname, charset="UTF-8",
            login_timeout=CONNECT_TIMEOUT_SECONDS, timeout=QUERY_TIMEOUT_SECONDS, as_dict=False, autocommit=True,
            encryption="require" if sslmode == "require" else "off",
        )
        try:
            cur = conn.cursor()
            cur.execute(f"SET LOCK_TIMEOUT {int(LOCK_TIMEOUT_MS)}")  # çalışan programı kilitte bekleterek yormayalım
            cur.close()
        except Exception:
            conn.close()
            raise
        return conn

    def _rows(self, sql: str) -> Iterator[tuple[list[str], tuple]]:
        conn = self._connect()
        try:
            cur = conn.cursor()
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

    dialect = "mssql"

    def schema(self) -> list[dict[str, object]]:
        """Okunabilir tablo ve sütunlar (sihirbaz için); yalnız bağlı veritabanı; en çok 300 tablo."""
        tables: dict[str, dict[str, object]] = {}
        for _, row in self._rows(_SCHEMA_SQL):
            schema, table, column, kind = (str(v) for v in row)
            key = table if schema == "dbo" else f"{schema}.{table}"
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


def create(options: Mapping[str, str]) -> MssqlBaglayici:
    return MssqlBaglayici(options)
