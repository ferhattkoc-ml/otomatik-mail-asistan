"""Katalog bağlayıcıları (14.1): kataloğu elle yüklemek yerine kaynaktan otomatik almak.

Kaynak türleri:
- `csv_url`   : zamanlı olarak bir https adresinden CSV çeker (isteğe bağlı Authorization başlığı, şifreli saklanır).
- `rest`      : https adresinden JSON (liste veya içinde liste olan nesne) çeker, profil sütunlarına göre CSV'ye çevirir.
- `db`        : sunucudaki bir SQLite dosyasında yalnız-okuma SELECT sorgusu çalıştırır (sütun adları profil sütunlarıyla aynı olmalı;
                başka veritabanları için CSV/REST dışa aktarımı kullanın, ek sürücü yüklenmez).
- `csv_file`  : sunucudaki bir CSV dosyasını okur (paylaşımlı klasör, zamanlanmış dışa aktarım).
- `webhook`   : dış sistem değişince `POST /api/catalog/webhook` ile CSV/JSON gönderir (Bearer jetonu; veritabanında yalnız özeti durur).

Her yol aynı kapıdan geçer (`CatalogSync.ingest`): önce panelle aynı doğrulama (`ManagedCatalog.preview`), sonra yalnız şu koşullarda
kendiliğinden uygulanır: otomatik uygulama açık, hatalı satır yok, kayıt sayısı ani düşmedi. Aksi halde yükleme panelde onay bekler ve
bildirim çıkar. Hata olan veya bozuk veri hiçbir zaman sessizce devreye girmez; önceki sürüm geçerli kalır.
"""

from __future__ import annotations

import csv
import hashlib
import io
import ipaddress
import json
import secrets
import socket
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from .catalog_manager import CatalogUpdateError, ManagedCatalog, MAX_UPLOAD_BYTES
from .db import epoch

KINDS = ("csv_url", "rest", "db", "csv_file", "webhook")
PULL_KINDS = ("csv_url", "rest", "db", "csv_file")
MIN_INTERVAL, MAX_INTERVAL = 15, 10080  # dakika
SHRINK_LIMIT = 0.5       # kayıt sayısı bu oranın altına düşerse otomatik uygulanmaz
SHRINK_MIN_ITEMS = 10    # küçük kataloglarda bu koruma devreye girmez
MAX_DB_ROWS = 100_000

HttpGet = Callable[[str, dict[str, str], float], tuple[int, bytes]]
Resolver = Callable[[str], list[str]]


class SyncError(Exception):
    """Kaynaktan veri alınamadı (kullanıcıya gösterilecek kısa, ayrıntısız mesaj)."""


# --- doğrulama -------------------------------------------------------------------------------

def _resolve(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None)})
    except OSError:
        raise SyncError("adres çözümlenemedi") from None


def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return not (addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast or addr.is_unspecified)


def validate_fetch_url(url: str, resolve: Resolver = _resolve) -> str:
    """Yalnız https; kimlik bilgisi yok; adres yalnız genel (internet) IP'lerine çözülür. Sunucunun iç ağa istek atması (SSRF) engellenir."""
    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or len(url) > 1000:
        raise ValueError("adres https:// ile başlamalı ve kullanıcı/parola içermemeli")
    for ip in resolve(parsed.hostname):
        if not _is_public(ip):
            raise ValueError("özel ağ veya yerel adreslere bağlanılamaz")
    return url


def validate_config(config: dict[str, object], resolve: Resolver = _resolve) -> dict[str, object]:
    kind = str(config.get("kind", ""))
    if kind not in KINDS:
        raise ValueError("kaynak türü geçersiz")
    out: dict[str, object] = {"kind": kind, "auto_apply": bool(config.get("auto_apply", False))}
    if kind == "webhook":
        return out
    interval = int(config.get("interval_minutes", 60) or 60)
    if not MIN_INTERVAL <= interval <= MAX_INTERVAL:
        raise ValueError(f"aralık {MIN_INTERVAL}-{MAX_INTERVAL} dakika olmalı")
    out["interval_minutes"] = interval
    location = str(config.get("location", "")).strip()
    if kind in ("csv_url", "rest"):
        out["location"] = validate_fetch_url(location, resolve)
        out["json_path"] = str(config.get("json_path", "")).strip()[:100]
    else:
        if not location or len(location) > 500 or "\x00" in location:
            raise ValueError("dosya yolu geçersiz")
        out["location"] = location
    if kind == "db":
        query = str(config.get("query", "")).strip().rstrip(";")
        if not query.lower().startswith("select") or ";" in query or len(query) > 2000:
            raise ValueError("sorgu tek bir SELECT olmalı")
        out["query"] = query
    return out


# --- kaynaktan veri alma -----------------------------------------------------------------------

def _default_get(url: str, headers: dict[str, str], timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - doğrulanmış https adresi
            return resp.status, resp.read(MAX_UPLOAD_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except (urllib.error.URLError, TimeoutError, OSError):
        raise SyncError("kaynağa ulaşılamadı") from None


def rows_to_csv(columns: list[str], rows: list[dict[str, object]]) -> bytes:
    """Sözlük listesini profil sütunlarıyla CSV'ye çevirir (anahtarlar büyük/küçük harf duyarsız eşlenir; olmayan sütun boş kalır)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        lowered = {str(k).strip().lower(): v for k, v in row.items()}
        writer.writerow(["" if lowered.get(c) is None else lowered.get(c) for c in columns])
    return out.getvalue().encode("utf-8")


def json_to_csv(columns: list[str], raw: bytes, json_path: str = "") -> bytes:
    try:
        data = json.loads(raw)
    except ValueError:
        raise SyncError("JSON okunamadı") from None
    if isinstance(data, dict):
        keys = [json_path] if json_path else ["items", "data", "results", "products", "urunler"]
        data = next((data[k] for k in keys if isinstance(data.get(k), list)), None)
    if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
        raise SyncError("JSON bir kayıt listesi değil")
    return rows_to_csv(columns, data)


class SourceFetcher:
    def __init__(self, columns: list[str], *, http_get: HttpGet = _default_get, resolve: Resolver = _resolve) -> None:
        self.columns, self.http_get, self.resolve = columns, http_get, resolve

    def fetch(self, config: dict[str, object], auth_header: str | None = None) -> bytes:
        kind = config["kind"]
        if kind in ("csv_url", "rest"):
            try:
                url = validate_fetch_url(str(config["location"]), self.resolve)  # her çekmede yeniden (DNS değişmiş olabilir)
            except ValueError as exc:
                raise SyncError(str(exc)) from None
            headers = {"accept": "application/json" if kind == "rest" else "text/csv, text/plain, */*"}
            if auth_header:
                headers["authorization"] = auth_header
            status, body = self.http_get(url, headers, 30.0)
            if status != 200:
                raise SyncError(f"kaynak HTTP {status} döndü")
            if len(body) > MAX_UPLOAD_BYTES:
                raise SyncError("kaynak çok büyük")
            return json_to_csv(self.columns, body, str(config.get("json_path", ""))) if kind == "rest" else body
        if kind == "csv_file":
            path = Path(str(config["location"]))
            try:
                if path.stat().st_size > MAX_UPLOAD_BYTES:
                    raise SyncError("dosya çok büyük")
                return path.read_bytes()
            except OSError:
                raise SyncError("dosya okunamadı") from None
        if kind == "db":
            return self._from_sqlite(str(config["location"]), str(config["query"]))
        raise SyncError("bu tür zamanlı çekilemez")

    def _from_sqlite(self, path: str, query: str) -> bytes:
        try:
            conn = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True, timeout=10)
        except sqlite3.Error:
            raise SyncError("veritabanı açılamadı") from None
        try:
            conn.execute("PRAGMA query_only=ON")
            cur = conn.execute(query)
            names = [d[0] for d in cur.description or []]
            rows = [dict(zip(names, r)) for r in cur.fetchmany(MAX_DB_ROWS + 1)]
        except sqlite3.Error:
            raise SyncError("sorgu çalıştırılamadı") from None
        finally:
            conn.close()
        if len(rows) > MAX_DB_ROWS:
            raise SyncError("sorgu çok fazla satır döndürdü")
        return rows_to_csv(self.columns, rows)


# --- uygulama kapısı -------------------------------------------------------------------------

@dataclass(frozen=True)
class SyncResult:
    status: str   # uygulandi | degisiklik_yok | bekliyor | hata
    note: str
    version_id: int | None = None


class CatalogSync:
    def __init__(self, catalog: ManagedCatalog) -> None:
        self.catalog = catalog

    def ingest(self, data: bytes, actor: str, now: datetime, *, auto_apply: bool) -> SyncResult:
        try:
            report = self.catalog.preview(data, actor, now)
        except CatalogUpdateError as exc:
            return SyncResult("hata", f"katalog doğrulanamadı: {exc}")
        active = next((v for v in self.catalog.versions(100) if v.active), None)
        if active and active.fingerprint == report["fingerprint"]:
            self.catalog.discard_pending()
            self.catalog.mark_checked(now.date())  # kaynak az önce okundu ve değişmedi: güncel
            return SyncResult("degisiklik_yok", "kaynak değişmemiş (güncel olarak işaretlendi)")
        errors, count = int(report["error_count"]), int(report.get("item_count", 0))
        if errors:
            return SyncResult("bekliyor", f"{errors} hatalı satır var; panelde inceleyip onaylayın")
        if active and active.item_count >= SHRINK_MIN_ITEMS and count < active.item_count * SHRINK_LIMIT:
            return SyncResult("bekliyor", f"kayıt sayısı {active.item_count} → {count} düştü; panelde inceleyip onaylayın")
        if not auto_apply:
            return SyncResult("bekliyor", "yeni katalog onay bekliyor")
        try:
            vid = self.catalog.apply_pending(str(report["fingerprint"]), actor, now)
        except CatalogUpdateError as exc:
            return SyncResult("hata", str(exc))
        self.catalog.mark_checked(now.date())
        return SyncResult("uygulandi", f"yeni katalog uygulandı (v{vid})", vid)


def token_digest(token: str) -> str:
    return hashlib.sha256(("katalog-webhook:" + token).encode("utf-8")).hexdigest()


def new_token() -> str:
    return "kw_" + secrets.token_urlsafe(32)


def parse_webhook_body(columns: list[str], body: bytes, content_type: str) -> bytes:
    """Webhook gövdesi CSV veya JSON olabilir; JSON ise profil sütunlarına göre CSV'ye çevrilir."""
    if "json" in content_type.lower():
        return json_to_csv(columns, body)
    return body


def due(last_run: int, interval_minutes: int, now: datetime) -> bool:
    return epoch(now) - last_run >= interval_minutes * 60


class SyncService:
    """Ayarlar + kaynak + kapı: zamanı gelince çeker, sonucu kaydeder. Çalıştırıcı ve panel aynısını kullanır."""

    def __init__(self, settings, catalog: ManagedCatalog, fetcher: SourceFetcher) -> None:
        self.settings, self.catalog, self.fetcher = settings, catalog, fetcher
        self.gate = CatalogSync(catalog)

    def _record(self, now: datetime, result: SyncResult) -> SyncResult:
        self.settings.put("catalog_sync_state", json.dumps({"at": epoch(now), "status": result.status, "note": result.note}, ensure_ascii=False))
        return result

    def state(self) -> dict[str, object] | None:
        raw = self.settings.get("catalog_sync_state", "")
        return json.loads(raw) if raw else None

    def run(self, now: datetime, actor: str = "eşitleme") -> SyncResult:
        config = self.settings.catalog_sync_config()
        if not config or config["kind"] not in PULL_KINDS:
            return SyncResult("hata", "zamanlı çekilecek bir kaynak ayarlanmamış")
        self.settings.put("catalog_sync_last_run", str(epoch(now)))
        try:
            data = self.fetcher.fetch(config, self.settings.catalog_auth())
        except SyncError as exc:
            return self._record(now, SyncResult("hata", str(exc)))
        return self._record(now, self.gate.ingest(data, actor, now, auto_apply=bool(config.get("auto_apply"))))

    def ingest_push(self, data: bytes, now: datetime) -> SyncResult:
        config = self.settings.catalog_sync_config() or {}
        return self._record(now, self.gate.ingest(data, "webhook", now, auto_apply=bool(config.get("auto_apply"))))

    def run_if_due(self, now: datetime) -> SyncResult | None:
        config = self.settings.catalog_sync_config()
        if not config or config["kind"] not in PULL_KINDS:
            return None
        last = self.settings.get("catalog_sync_last_run", "")
        if last.isdigit() and not due(int(last), int(config.get("interval_minutes", 60)), now):
            return None
        return self.run(now)
