"""Çalıştırıcı süreç (11.2): panelde girilen ayarlarla gerçek posta kutusunu işler.

Her turda ayarlar yeniden okunur: panelden model/anahtar veya mail kutusu değişince süreç yeniden başlatılmadan geçerli olur.
Ayar eksikse (model anahtarı, mail kutusu, firma adı) tur atlanır, durum `ayar_eksik` olarak kaydedilir ve panelde görünür;
hiçbir mail işlenmez/okunmaz. Her turun sonunda nabız yazılır ve gerekirse webhook bildirimi gönderilir.
"""

from __future__ import annotations

import json
import os
import signal
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Callable, Mapping

from . import company_info, measure
from .catalog_source import CatalogSource
from .conversation import ConversationSettings
from .health import WorkerStatus
from .mail_io import MailSender, MailSource
from .mailbox import ImapSource, MailboxConfig, SmtpSender
from .mailqueue import MailQueue
from .model_client import MeteredClient, ModelClient
from .notifications import Notifier
from .outbox import Outbox
from .pipeline import Pipeline, PipelineConfig
from .policy import AutoSendSettings
from .profile import Profile
from .providers import LayeredClient, Transport, make_client
from .limits import RateLimiter
from .runner import RunSummary, Runner
from .settings_store import SecretsUnavailable, SettingsStore
from .compose import ReplySettings, StockDisplay
from .catalog_manager import ManagedCatalog
from .catalog_sync import CatalogSync, SourceFetcher, SyncService
from .connector import ConnectorService
from .stock_layer import StockOverlay, StockStore
from .retention import DEFAULT_DAYS, Retention
from .memory import DEFAULT_MEMORY_DAYS, CustomerMemory
from .stats import OutcomeLog, SqliteUsageLog
from .store import SqliteConversationStore, SqliteRequestStore
from .customer_prices import CustomerPrices
from .templates import Templates


ROOT = Path(__file__).resolve().parents[2]


class Worker:
    def __init__(self, conn, profile: Profile, templates: Templates, catalog: CatalogSource, *,
                 environ: Mapping[str, str] | None = None, master_key: str | None = None,
                 provider_transport: Transport | None = None, oauth_transport: Transport | None = None,
                 source: MailSource | None = None, sender: MailSender | None = None, model: ModelClient | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.conn, self.profile, self.templates, self.catalog = conn, profile, templates, catalog
        self.env = dict(os.environ if environ is None else environ)
        self.settings = SettingsStore(conn, master_key)
        self.status = WorkerStatus(conn)
        self.notifier = Notifier(conn)
        self.retention = Retention(conn)
        self.provider_transport, self.oauth_transport = provider_transport, oauth_transport
        self.sync_io: dict | None = None  # testler için: {"http_get": ..., "resolve": ...}
        self.connectors_dir = Path(self.env.get("POSTA_BAGLAYICILAR") or ROOT / "connectors")
        self.stock = StockStore(conn)
        # Müşteriye giden cevaplar, bağlayıcı ayarlıysa stoku ayrı stok katmanından alır (eskiyse söylemez).
        self._served = StockOverlay(catalog, self.stock, enabled=self._connector_on, max_age_minutes=self._stock_max_age,
                                    clock=lambda: self.clock())
        self._source, self._sender, self._model, self.clock = source, sender, model, clock
        self._imap_cache: tuple[tuple[MailboxConfig, str], ImapSource] | None = None

    # --- kurulum ----------------------------------------------------------------

    def _missing(self) -> tuple[list[str], MailboxConfig | None]:
        """Eksik ayarların adları ve (varsa) mail kutusu yapılandırması."""
        missing: list[str] = []
        problem = self._not_before()[1]
        if problem:
            missing.append(problem)
        mailbox = None
        if self._source is None or self._sender is None:
            mailbox = self.settings.mailbox_config(oauth_transport=self.oauth_transport, clock=self.clock)
            if mailbox is None:
                missing.append("mail kutusu")
        if self._model is None and self.settings.provider_config() is None:
            missing.append("model API anahtarı")
        elif self._model is None and self.settings.layer_configs() is None:
            missing.append("görev için seçilen ikinci servisin API anahtarı")
        if not self.settings.get("company_name", "").strip():
            missing.append("firma adı")
        return missing, mailbox

    def _only_from(self) -> tuple[str, ...]:
        """Geçici deneme süzgeci (POSTA_SADECE_GONDEREN=ad@alan.com,...): yalnız bu adreslerden gelen mailler işlenir.
        Kapatmak için değişkeni kaldırın; panelde kayıtlı hiçbir ayar değişmez."""
        raw = self.env.get("POSTA_SADECE_GONDEREN", "")
        return tuple(a.strip() for a in raw.split(",") if a.strip())

    def _not_before(self) -> tuple[datetime | None, str]:
        """Geçici deneme süzgeci (POSTA_SADECE_SONRASI=2026-12-25T20:00+03:00): bu andan önce kutuya düşen mailler işlenmez.
        (Süzgeç, hata) döner; geçersiz değer sessizce yok sayılmaz, tur "ayar eksik" olur (yanlışlıkla eski postayı işlemesin)."""
        raw = self.env.get("POSTA_SADECE_SONRASI", "").strip()
        if not raw:
            return None, ""
        try:
            value = datetime.fromisoformat(raw)
        except ValueError:
            return None, "POSTA_SADECE_SONRASI geçersiz (örnek: 2026-12-25T20:00+03:00)"
        if value.tzinfo is None:
            return None, "POSTA_SADECE_SONRASI saat dilimi içermeli (örnek: 2026-12-25T20:00+03:00)"
        return value, ""

    def _imap(self, config: MailboxConfig) -> ImapSource:
        config = replace(config, only_from=self._only_from(), not_before=self._not_before()[0])
        key = (config, self.settings.credentials_fingerprint())  # ayar/kimlik değişince yeni; değişmediyse "okundu" kuyruğu ve jeton korunur
        if self._imap_cache is None or self._imap_cache[0] != key:
            self._imap_cache = (key, ImapSource(config))
        return self._imap_cache[1]

    def _budget(self) -> Decimal | None:
        raw = self.env.get("POSTA_GUNLUK_BUTCE", "").strip()
        if not raw:
            return None
        try:
            value = Decimal(raw)
        except InvalidOperation:
            return None
        return value if value > 0 else None

    def build_runner(self, now: datetime) -> tuple[Runner | None, str]:
        missing, mailbox = self._missing()
        if missing:
            return None, "eksik ayar: " + ", ".join(missing)
        if self._model is not None:
            model: ModelClient = self._model
        else:
            built = self.settings.layer_configs()
            assert built is not None
            config, per_layer = built
            inner = LayeredClient(make_client(config, self.provider_transport),
                                  {name: make_client(c, self.provider_transport) for name, c in per_layer.items()})
            model = MeteredClient(inner, SqliteUsageLog(self.conn), {},
                                  daily_budget=self._budget(), clock=self.clock)
        source, sender = self._source, self._sender
        domain = "local.invalid"
        own: tuple[str, ...] = ()
        if mailbox is not None:
            source, sender = self._imap(mailbox), SmtpSender(mailbox)
            domain = mailbox.sender_address.rsplit("@", 1)[1]
            own = (mailbox.sender_address.lower(), mailbox.username.strip().lower())
        config = PipelineConfig(domain=domain, own_addresses=own, reply=self._reply_settings(),
                                send=AutoSendSettings.from_env(self.env), conversation=ConversationSettings(),
                                info=company_info.answerable(company_info.load(self.settings.get(company_info.SETTING_KEY))))
        pipeline = Pipeline(self.profile, self.templates, self._served, model,
                            conversations=SqliteConversationStore(self.conn), requests=SqliteRequestStore(self.conn),
                            outbox=Outbox(self.conn), limiter=RateLimiter(self.conn), config=config,
                            prices=CustomerPrices(self.conn))
        assert source is not None and sender is not None
        return Runner(pipeline, MailQueue(self.conn), source, sender, outcomes=OutcomeLog(self.conn), memory=CustomerMemory(self.conn)), ""

    # --- tur --------------------------------------------------------------------

    def tick(self) -> RunSummary | None:
        now = self.clock()
        try:
            runner, problem = self.build_runner(now)
        except SecretsUnavailable as exc:
            self.status.beat(now, "ayar_eksik", f"şifreli depo açılamadı: {exc}")
            return None
        if runner is None:
            self.status.beat(now, "ayar_eksik", problem)
            return None
        try:
            summary = runner.run_once(now)
        except Exception as exc:  # noqa: BLE001 - süreç bir turun hatasıyla ölmez; ayrıntı yazılmaz (müşteri verisi olabilir)
            self.status.beat(now, "hata", f"tur başarısız ({type(exc).__name__})")
            return None
        self.status.beat(now, "calisiyor", "", ran=True, mail=summary.fetched > 0, processed=summary.processed,
                         fetch_error=summary.fetch_error)
        self._notify(now)
        self._weekly(now)
        self._purge_daily(now)
        self._sync_catalog(now)
        self._sync_connector(now)
        return summary

    def _reply_settings(self) -> ReplySettings:
        mode, low = self.settings.stock_display()
        return ReplySettings(self.settings.get("company_name").strip(), stock_display=StockDisplay(mode), low_stock=low)

    def _connector_on(self) -> bool:
        return bool(self.settings.get("connector", ""))

    def _stock_max_age(self) -> int:
        from .connector import ConnectorConfig

        try:
            raw = self.settings.get("connector", "")
            return ConnectorConfig.parse(json.loads(raw)).stock_max_age if raw else 15
        except (ValueError, TypeError):
            return 15

    def _sync_connector(self, now: datetime) -> None:
        """Ayarlı bağlayıcıdan ürün ve stoğu zamanı gelince çeker; hata mail akışını durdurmaz (durum panelde görünür)."""
        if not isinstance(self.catalog, ManagedCatalog):
            return
        try:
            ConnectorService(self.settings, CatalogSync(self.catalog), self.stock, self.connectors_dir,
                             list(self.profile.catalog_columns())).run_if_due(now)
        except Exception:  # noqa: BLE001 - bağlayıcı hatası asistanı durdurmaz
            pass

    def _sync_catalog(self, now: datetime) -> None:
        """Ayarlıysa katalog kaynağını zamanı gelince çeker; hata mail akışını durdurmaz (sonuç panelde ve bildirimde görünür)."""
        if not isinstance(self.catalog, ManagedCatalog):
            return
        try:
            fetcher = SourceFetcher(list(self.profile.catalog_columns()), **(self.sync_io or {}))
            SyncService(self.settings, self.catalog, fetcher).run_if_due(now)
        except Exception:  # noqa: BLE001 - eşitleme hatası asistanı durdurmaz
            pass

    def _purge_daily(self, now: datetime) -> None:
        """Günde bir kez saklama süresi dolan kayıtları temizler (ayar yoksa 30 gün)."""
        if self.settings.get("last_purge_day") == now.date().isoformat():
            return
        raw = self.settings.get("retention_days", "")
        mem = self.settings.get("memory_days", "")
        self.retention.purge_expired(now, int(raw) if raw.isdigit() else DEFAULT_DAYS, int(mem) if mem.isdigit() else DEFAULT_MEMORY_DAYS)
        self.settings.put("last_purge_day", now.date().isoformat())
        self.settings.put("last_purge", now.isoformat(timespec="minutes"))

    def _notify(self, now: datetime) -> None:
        try:
            url = self.settings.webhook()
            if url:
                _, note = self.notifier.dispatch(url, now)
                self.settings.put("webhook_last", f"{now.isoformat(timespec='minutes')} · {note}")
        except SecretsUnavailable:
            pass

    def _weekly(self, now: datetime) -> None:
        """Açıksa, biten haftanın özetini webhook'a haftada bir kez yollar. Hata olursa en erken 1 saat sonra yeniden dener."""
        due, week = measure.weekly_due(self.settings.get, now)
        if not due:
            return
        tried = self.settings.get(measure.WEEKLY_TRIED, "")
        if tried and now - datetime.fromisoformat(tried) < timedelta(hours=1):
            return
        try:
            url = self.settings.webhook()
        except SecretsUnavailable:
            return
        if not url:
            return
        self.settings.put(measure.WEEKLY_TRIED, now.isoformat(timespec="seconds"))
        ok, note = self.notifier.post(url, str(measure.weekly(self.conn, now)["text"]), self.provider_transport)
        if ok:
            self.settings.put(measure.WEEKLY_LAST, week)
        self.settings.put("weekly_summary_note", f"{now.isoformat(timespec='minutes')} · {note}")

    def run_forever(self, interval: float, stop: threading.Event | None = None, log: Callable[[str], None] = print) -> None:
        stop = stop or threading.Event()
        self.status.start(self.clock())
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, lambda *_: stop.set())
            except ValueError:  # ana iş parçacığı değil (test)
                pass
        log(f"Çalıştırıcı başladı (aralık {interval:g} sn). Durdurmak için Ctrl+C.")
        while not stop.is_set():
            summary = self.tick()
            health = self.status.read(self.clock())
            if summary is None:
                log(f"[{health.state}] {health.note}")
            elif summary.fetched or summary.processed or summary.sent or summary.fetch_error:
                log(f"alınan {summary.fetched} | işlenen {summary.processed} | gönderilen {summary.sent}"
                    + (f" | kutu hatası: {summary.fetch_error}" if summary.fetch_error else ""))
            stop.wait(interval)
        log("Çalıştırıcı durdu.")
