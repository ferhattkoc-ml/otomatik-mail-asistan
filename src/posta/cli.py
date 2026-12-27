"""Komut satırı. `posta demo`: simülatör gelen kutusuyla tüm akışı gösterir.

Varsayılan mod kayıtlı model yanıtlarını oynatır: API anahtarı ve maliyet yok, her çalıştırmada
aynı sonuç. `--canli` gerçek sağlayıcıyı çağırır (anahtar ortam değişkeninden okunur:
ANTHROPIC_API_KEY, OPENAI_API_KEY veya GEMINI_API_KEY); `--kaydet dosya` canlı yanıtları
kayda ekler. Demo saati sabittir (`--tarih`), çünkü örnek katalog belirli bir tarihte güncellendi.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .catalog import load_catalog_data
from .catalog_source import SqliteCatalog
from .compose import ReplySettings
from .db import connect
from .limits import RateLimiter
from .mail_io import SimulatedMailbox
from .mailqueue import MailQueue
from .model_client import ModelClient, RecordingClient, ReplayClient
from .models import Email
from .outbox import Outbox, OutboxKind
from .pipeline import Pipeline, PipelineConfig
from .profile import load_profile
from .providers import ProviderConfig, make_client
from .runner import Runner
from .store import SqliteConversationStore, SqliteRequestStore
from .templates import load_templates

ROOT = Path(__file__).resolve().parents[2]
DEMO_DATE = "2026-12-20"
COMPANIES = {"vida": "Örnek Bağlantı Elemanları A.Ş.", "hali_yikama": "Örnek Halı Yıkama", "ayakkabi": "Örnek Ayakkabı",
             "matbaa": "Örnek Matbaa", "telefon_aksesuar": "Örnek Telefon Aksesuar", "mobilya": "Örnek Mobilya",
             "oto_yedek_parca": "Örnek Oto Yedek Parça"}
DEFAULT_COMPANY = "Örnek Firma"
ENV_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}


def _load_mails(directory: Path) -> list[Email]:
    files = sorted(directory.glob("*.json"))
    if not files:
        raise SystemExit(f"{directory}: örnek mail bulunamadı")
    return [Email.model_validate_json(f.read_text(encoding="utf-8")) for f in files]


def _profile_path(value: str) -> Path:
    """`--profil` bir dosya yolu ya da `profiles/` altındaki kısa ad olabilir (örn. `oto_yedek_parca`)."""
    path = Path(value)
    if path.exists():
        return path
    short = ROOT / "profiles" / f"{value}.yaml"
    if short.exists():
        return short
    names = ", ".join(sorted(p.stem for p in (ROOT / "profiles").glob("*.yaml")))
    raise SystemExit(f"profil bulunamadı: {value!r}. Hazır sektörler: {names} (liste için: posta profiller)")


def cmd_profiles(args: argparse.Namespace) -> int:
    for path in sorted((ROOT / "profiles").glob("*.yaml")):
        try:
            profile = load_profile(path)
            count = len(load_catalog_data(profile, profile.catalog_path.read_bytes()).catalog.items)  # type: ignore[union-attr]
            asked = ", ".join(f.name for f in profile.fields)
            print(f"{path.stem:<18} {profile.name:<24} {count:>3} örnek ürün | sorulan alanlar: {asked}")
        except Exception as exc:  # noqa: BLE001 - bozuk profil listeyi durdurmasın
            print(f"{path.stem:<18} OKUNAMADI: {str(exc).splitlines()[0][:80]}")
    print("\nKullanım: posta sunucu --profil <ad>   (ör. posta sunucu --profil oto_yedek_parca)")
    return 0


def _sample_dir(stem: str) -> Path:
    """Örnek veri klasörü: vida ilk örnek olduğu için düz klasörde, diğerleri kendi alt klasöründe."""
    return ROOT / "data" / "ornek" if stem == "vida" else ROOT / "data" / "ornek" / stem


def _client(args: argparse.Namespace) -> ModelClient:
    if args.canli:
        key = os.environ.get(ENV_KEYS[args.saglayici], "")
        if not key:
            raise SystemExit(f"{ENV_KEYS[args.saglayici]} ortam değişkeni boş; canlı mod için gerekli")
        from .providers import available_providers
        default_model = next(p.default_model for p in available_providers() if p.id == args.saglayici)
        client: ModelClient = make_client(ProviderConfig(args.saglayici, args.model or default_model, key))
        return RecordingClient(client, Path(args.kaydet)) if args.kaydet else client
    record = Path(args.kayit)
    if not record.exists():
        raise SystemExit(f"{record}: kayıt dosyası yok (canlı mod için --canli ile ve --kaydet ile üretin)")
    return ReplayClient.from_file(record)


def _indent(text: str) -> str:
    return "\n".join("    " + line if line else "" for line in text.splitlines())


def cmd_demo(args: argparse.Namespace) -> int:
    profile = load_profile(_profile_path(args.profil))
    stem = _profile_path(args.profil).stem
    base = _sample_dir(stem)
    templates = load_templates(Path(args.sablon) if args.sablon else (profile.template_path or ROOT / "templates" / "tr.yaml"))
    mails = _load_mails(Path(args.postalar) if args.postalar else base / "postalar")
    args.kayit = args.kayit or str(base / "model_yanitlari.jsonl")
    try:
        now = datetime.fromisoformat(args.tarih).replace(hour=12, tzinfo=timezone.utc)
    except ValueError:
        raise SystemExit(f"--tarih geçersiz: {args.tarih!r} (YYYY-AA-GG)") from None

    conn = connect(args.veritabani or ":memory:")
    if args.veritabani and conn.execute("SELECT 1 FROM mails LIMIT 1").fetchone():
        raise SystemExit(f"{args.veritabani}: veritabanında zaten mail var; demo verisini boş bir dosyaya yazın")
    box = SimulatedMailbox()
    outbox = Outbox(conn)
    if args.veritabani:  # panelde "Firma bilgileri" sayfası örnek cevaplarla dolu görünsün (uydurma)
        from . import company_info
        from .settings_store import SettingsStore

        company = args.firma or COMPANIES.get(stem, DEFAULT_COMPANY)
        sample = {"hakkimizda": f"{company} olarak {profile.name.lower()} alanında hizmet veriyoruz. (Örnek metin; kendi cevabınızla değiştirin.)",
                  "adres": "Örnek Mah. Örnek Cad. No:1, Nilüfer / Bursa. (Örnek adres.)",
                  "saatler": "Hafta içi 09:00-18:00, cumartesi 09:00-13:00. (Örnek metin.)",
                  "iletisim": "Telefon: 0 (224) 000 00 00, e-posta: destek@ornek-firma.com. (Örnek bilgi.)",
                  "kargo": "Siparişler 1-2 iş günü içinde anlaşmalı kargo ile gönderilir. (Örnek metin.)",
                  "iade": "Kullanılmamış ürünler 14 gün içinde iade edilebilir. (Örnek metin.)",
                  "odeme": "Havale/EFT ve kredi kartı kabul edilir. (Örnek metin.)"}
        SettingsStore(conn).put(company_info.SETTING_KEY, company_info.dump(
            [company_info.InfoTopic(i, q, sample.get(i, "")) for i, q, _ in company_info.DEFAULTS]))
    client = _client(args)
    outcomes = None
    if args.veritabani:  # panel için: çağrı ve mail sonuçları kalıcı kaydedilir
        from .model_client import MeteredClient
        from .stats import OutcomeLog, SqliteUsageLog
        client = MeteredClient(client, SqliteUsageLog(conn), {}, clock=lambda: now)
        outcomes = OutcomeLog(conn)
    config = PipelineConfig(domain="ornek-firma.com", own_addresses=("destek@ornek-firma.com",),
                            reply=ReplySettings(args.firma or COMPANIES.get(stem, DEFAULT_COMPANY)), polish=not args.cilasiz)
    pipeline = Pipeline(profile, templates, SqliteCatalog.from_profile(profile), client,
                        conversations=SqliteConversationStore(conn), requests=SqliteRequestStore(conn),
                        outbox=outbox, limiter=RateLimiter(conn), config=config)
    runner = Runner(pipeline, MailQueue(conn), box, box, outcomes=outcomes)

    for m in mails:
        box.deliver(m)
    first = runner.run_once(now)
    runner.run_once(now + timedelta(seconds=config.send.delay_seconds + 1))

    entries = {e.conv_key: e for e in outbox.list()}
    print(f"Posta Asistan demo | {len(mails)} mail | profil: {_profile_path(args.profil).stem}\n")
    for m in mails:
        print("=" * 72)
        print(f"GELEN  {m.sender_name or m.sender}: {m.subject}")
        print(_indent(m.text))
        entry = entries.get(m.message_id.strip().lower())
        if entry is None:
            print("\nASİSTAN  cevap yok (ön eleme veya sessizlik)")
            continue
        kind = "otomatik gönderildi" if entry.kind is OutboxKind.AUTO else "TASLAK (insan onayı bekliyor)"
        why = f" | neden: {'; '.join(entry.reasons)}" if entry.reasons else ""
        print(f"\nASİSTAN  {kind}{why}")
        print(_indent(entry.mail.body))
    print("=" * 72)
    requests = pipeline.requests.list()
    print(f"\nTalep kartları: {len(requests)}")
    for r in requests:
        c = r["contact"]
        print(f"  {c['name']} <{c['email']}> | genel toplam: {r['grand_total'] or '-'}")
        for ln in r["lines"]:
            print(f"    - {ln['description']} ({ln['code'] or 'çözülmedi'}) x {ln['quantity']} = {ln['total'] or '-'}")
    print(f"\nGönderilen: {len(box.sent)} | taslak: {len(outbox.drafts())} | "
          f"kuyruk: {runner.queue.counts()} | tur 1: {first.results}")
    return 0


def cmd_olc(args: argparse.Namespace) -> int:
    from .evaluate import evaluate, format_report, gold_check, load_cases

    profile = load_profile(_profile_path(args.profil))
    stem = _profile_path(args.profil).stem
    templates = load_templates(profile.template_path or ROOT / "templates" / "tr.yaml")
    source = SqliteCatalog.from_profile(profile)
    cases = load_cases(Path(args.veri or ROOT / "data" / "olcum" / f"{stem}.jsonl"), args.bolum)
    problems = gold_check(profile, source, cases)
    if problems:
        raise SystemExit("etiket hatası:\n  " + "\n  ".join(problems))
    key = os.environ.get(ENV_KEYS[args.saglayici], "")
    if not key:
        raise SystemExit(f"{ENV_KEYS[args.saglayici]} ortam değişkeni boş")
    from .providers import available_providers
    model = args.model or next(p.default_model for p in available_providers() if p.id == args.saglayici)
    client = make_client(ProviderConfig(args.saglayici, model, key))
    report = evaluate(client, profile, source, templates, cases, today=datetime.fromisoformat(args.tarih).date(),
                      repeat=args.tekrar)
    print(format_report(report, f"{stem} | {args.saglayici}/{model} | bölüm: {args.bolum} | tekrar: {args.tekrar}"))
    if args.json:
        import json
        Path(args.json).write_text(json.dumps({"metrics": report.metrics, "by_category": report.by_category,
                                               "failures": report.failures, "calls": report.calls,
                                               "input_tokens": report.input_tokens,
                                               "output_tokens": report.output_tokens}, ensure_ascii=False, indent=2),
                                   encoding="utf-8")
    return 0


def cmd_admin(args: argparse.Namespace) -> int:
    """İlk yönetici hesabını kurar (sonraki kullanıcılar panelden eklenir). Parola komut satırı argümanı olmaz (kabuk geçmişine yazılmasın)."""
    import getpass

    from .api.auth import AdminAuth, SetupError

    auth = AdminAuth(connect(args.veritabani))
    if args.sifirla:
        try:
            temp = auth.reset_password(args.kullanici)
        except SetupError as exc:
            print(f"Sıfırlanamadı: {exc}", file=sys.stderr)
            return 1
        print(f"{args.kullanici} için geçici parola (ilk girişte değiştirilir; bir daha gösterilmez):\n\n  {temp}")
        return 0
    password = os.environ.get("POSTA_YONETICI_PAROLA") or getpass.getpass("Parola (en az 12 karakter): ")
    if not os.environ.get("POSTA_YONETICI_PAROLA") and getpass.getpass("Parola (tekrar): ") != password:
        print("Parolalar eşleşmedi.", file=sys.stderr)
        return 1
    try:
        auth.create_admin(args.kullanici, password, datetime.now(timezone.utc))
        if args.eposta:
            auth.set_email(args.kullanici, args.eposta)
    except SetupError as exc:
        print(f"Hesap oluşturulamadı: {exc}", file=sys.stderr)
        return 1
    print(f"Yönetici hesabı oluşturuldu: {args.kullanici}")
    from .settings_store import ENV_MASTER_KEY, generate_master_key

    if not os.environ.get(ENV_MASTER_KEY):
        print(f"\nAPI anahtarlarını şifrelemek için ana anahtar üretildi. BİR KEZ gösterilir, güvenli bir yere kaydedin;\n"
              f"sunucuyu başlatırken {ENV_MASTER_KEY} ortam değişkeni olarak verin (veritabanı dosyasında saklanmaz):\n\n"
              f"  {ENV_MASTER_KEY}={generate_master_key()}\n\n"
              "Kaybolursa kayıtlı API anahtarları okunamaz; panelden yeniden girersiniz.")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    """Gerçek posta kutusunu işleyen çalıştırıcı: ayarlar panelden okunur (model anahtarı, mail kutusu, firma adı)."""
    from .catalog_manager import ManagedCatalog
    from .worker import Worker

    conn = connect(args.veritabani)
    profile = load_profile(_profile_path(args.profil))
    templates = load_templates(Path(args.sablon) if args.sablon else (profile.template_path or ROOT / "templates" / "tr.yaml"))
    worker = Worker(conn, profile, templates, ManagedCatalog(profile, conn))
    if args.bir_tur:
        summary = worker.tick()
        health = worker.status.read(datetime.now(timezone.utc))
        print(f"durum: {health.state}" + (f" ({health.note})" if health.note else "")
              + (f" | alınan {summary.fetched} işlenen {summary.processed} gönderilen {summary.sent}" if summary else ""))
        return 0 if health.state == "calisiyor" else 1
    worker.run_forever(args.aralik)
    return 0


def _parse_options(pairs: list[str]) -> dict[str, str]:
    options: dict[str, str] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"seçenek ad=değer biçiminde olmalı: {key or pair!r}")
        options[key.strip()] = value
    return options


def cmd_connector(args: argparse.Namespace) -> int:
    """Bağlayıcıları listeler, dener (yalnız okur, kaydetmez), ayarlar veya kapatır."""
    import csv
    import io
    import json

    from .catalog_manager import ManagedCatalog
    from .catalog_sync import CatalogSync
    from .connector import (ConnectorConfig, ConnectorError, ConnectorService, list_connectors, load_connector,
                            ensure_data, read_products, read_stock, supports_products, supports_stock)
    from .settings_store import SettingsStore
    from .stock_layer import StockStore

    directory = Path(os.environ.get("POSTA_BAGLAYICILAR") or ROOT / "connectors")
    if args.islem == "liste":
        names = list_connectors(directory)
        print("\n".join(names) if names else f"bağlayıcı yok ({directory})")
        return 0
    conn = connect(args.veritabani)
    profile = load_profile(_profile_path(args.profil))
    settings = SettingsStore(conn)
    service = ConnectorService(settings, CatalogSync(ManagedCatalog(profile, conn)), StockStore(conn), directory,
                               list(profile.catalog_columns()))
    if args.islem == "kapat":
        service.set_config(None)
        print("bağlayıcı kapatıldı; stok yine katalogdaki sütundan gelir.")
        return 0
    if args.islem == "durum":
        config = service.config()
        print(f"bağlayıcı: {config.name}" if config else "bağlayıcı ayarlanmamış")
        if config:
            print(json.dumps(service.state(), ensure_ascii=False, indent=2))
        return 0
    try:
        options = _parse_options(args.secenek)
        if not args.ad:
            raise ValueError("--ad gerekli")
        config = ConnectorConfig.parse({
            "name": args.ad, "options": options, "products_every": args.urun_aralik, "stock_every": args.stok_aralik,
            "stock_max_age": args.stok_omru, "auto_apply": args.otomatik})
        connector = load_connector(directory, config.name, config.options)
        ensure_data(connector)
        if args.islem == "dene":
            if supports_products(connector):
                data = read_products(connector, list(profile.catalog_columns()))
                rows = max(0, len(list(csv.reader(io.StringIO(data.decode("utf-8"))))) - 1)
                print(f"ürün: {rows} satır okundu")
            if supports_stock(connector):
                levels = read_stock(connector)
                print(f"stok: {len(levels)} ürün, {sum(1 for q in levels.values() if q > 0)} tanesi stokta")
            print("hiçbir şey kaydedilmedi.")
            return 0
    except (ValueError, ConnectorError) as exc:
        print(f"hata: {exc}", file=sys.stderr)
        return 1
    service.set_config(config)  # islem == "ayarla"
    print(f"bağlayıcı ayarlandı: {config.name}. Çalıştırıcı (posta calistir) zamanı gelince çeker.")
    return 0


def cmd_privacy(args: argparse.Namespace) -> int:
    """Saklama süresi dolanı temizler veya bir adresin tüm verisini siler; silme kayıtlarını yedek için dışa/içe aktarır."""
    from .memory import DEFAULT_MEMORY_DAYS
    from .retention import DEFAULT_DAYS, Retention
    from .settings_store import SettingsStore

    conn = connect(args.veritabani)
    retention, now = Retention(conn), datetime.now(timezone.utc)
    if args.adres:
        try:
            counts = retention.forget_sender(args.adres, now)
        except ValueError as exc:
            print(f"Silinemedi: {exc}", file=sys.stderr)
            return 1
        print(f"Silindi: {counts.as_dict()} (adres kayda yazılmadı; yalnız tuzlu özeti silme kaydında)")
    elif args.disa_aktar:
        Path(args.disa_aktar).write_text("\n".join(retention.export_tombstones()) + "\n", encoding="utf-8")
        print(f"{len(retention.export_tombstones())} silme kaydı yazıldı: {args.disa_aktar}")
    elif args.ice_aktar:
        lines = Path(args.ice_aktar).read_text(encoding="utf-8").split()
        print(f"{retention.import_tombstones(lines, now)} silme kaydı alındı")
    elif args.yeniden_uygula:
        print(f"Silme kayıtları yeniden uygulandı: {retention.apply_tombstones().as_dict()}")
    else:
        store = SettingsStore(conn)
        days, mem = store.get("retention_days", ""), store.get("memory_days", "")
        counts = retention.purge_expired(now, args.gun or (int(days) if days.isdigit() else DEFAULT_DAYS),
                                         int(mem) if mem.isdigit() else DEFAULT_MEMORY_DAYS)
        print(f"Süresi dolanlar temizlendi: {counts.as_dict()}")
    return 0


def cmd_notify(args: argparse.Namespace) -> int:
    """Bildirilmemiş maddeleri webhook'a yollar. Zamanlayıcıdan (cron) düzenli çalıştırılır; işçi ileride aynısını çağırır."""
    from .notifications import Notifier
    from .settings_store import SecretsUnavailable, SettingsStore

    conn = connect(args.veritabani)
    settings = SettingsStore(conn)
    try:
        url = settings.webhook()
    except SecretsUnavailable as exc:
        print(f"Webhook okunamadı: {exc}", file=sys.stderr)
        return 1
    if not url:
        print("Webhook adresi girilmemiş (panel > Ayarlar).")
        return 0
    now = datetime.now(timezone.utc)
    sent, note = Notifier(conn).dispatch(url, now)
    settings.put("webhook_last", f"{now.isoformat(timespec='minutes')} · {note}")
    print(f"{sent} madde bildirildi ({note}).")
    return 0 if sent or note in {"bildirilecek yeni madde yok", "tamam"} else 1


def cmd_server(args: argparse.Namespace) -> int:
    import uvicorn

    from .api.app import create_app

    conn = connect(args.veritabani)
    from .api.auth import AdminAuth

    if not AdminAuth(conn).has_admin():
        print("Yönetici hesabı yok. Önce: posta yonetici --kullanici ADI", file=sys.stderr)
        return 1
    from .catalog_manager import ManagedCatalog

    catalog = ManagedCatalog(load_profile(_profile_path(args.profil)), conn)
    app = create_app(conn, catalog=catalog, templates=load_templates(catalog.profile.template_path or ROOT / "templates" / "tr.yaml"), cookie_secure=not args.guvenli_cerez_kapat)
    uvicorn.run(app, host=args.adres, port=args.port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="posta", description="Katalog destekli e-posta asistanı")
    sub = parser.add_subparsers(dest="komut", required=True)
    d = sub.add_parser("demo", help="simülatör gelen kutusuyla örnek mailleri baştan sona işler")
    d.add_argument("--profil", default=os.environ.get("POSTA_PROFIL") or str(ROOT / "profiles" / "vida.yaml"))
    d.add_argument("--sablon", default="", help="boşsa profildeki `sablon`, o da yoksa genel Türkçe şablonlar")
    d.add_argument("--postalar", default="", help="boşsa profile ait örnek mailler")
    d.add_argument("--kayit", default="", help="oynatılacak kayıtlı model yanıtları (boşsa profile ait kayıt)")
    d.add_argument("--firma", default="", help="cevap imzasındaki firma adı")
    d.add_argument("--tarih", default=DEMO_DATE, help="demo saati (örnek katalog bu tarihe göre güncel)")
    d.add_argument("--cilasiz", action="store_true", help="üslup cilasını kapat (yalnız şablonlu cevap)")
    d.add_argument("--veritabani", default="", help="verilirse demo verisi bu SQLite dosyasına yazılır (panelde görmek için)")
    d.add_argument("--canli", action="store_true", help="gerçek sağlayıcıyı çağır (anahtar ortam değişkeninden)")
    d.add_argument("--saglayici", choices=sorted(ENV_KEYS), default="anthropic")
    d.add_argument("--model", default="")
    d.add_argument("--kaydet", default="", help="canlı yanıtları bu JSONL dosyasına ekle")
    d.set_defaults(func=cmd_demo)
    o = sub.add_parser("olc", help="etiketli maillerle anlama katmanını ölçer (gerçek sağlayıcı çağırır)")
    o.add_argument("--profil", default=os.environ.get("POSTA_PROFIL") or str(ROOT / "profiles" / "vida.yaml"))
    o.add_argument("--veri", default="")
    o.add_argument("--bolum", choices=["dev", "test", "hepsi"], default="dev")
    o.add_argument("--saglayici", choices=sorted(ENV_KEYS), default="anthropic")
    o.add_argument("--model", default="")
    o.add_argument("--tekrar", type=int, default=1)
    o.add_argument("--tarih", default=DEMO_DATE)
    o.add_argument("--json", default="")
    o.set_defaults(func=cmd_olc)
    y = sub.add_parser("yonetici", help="ilk yönetici hesabını oluşturur (parola sorulur); --sifirla ile kayıp parola kurtarılır")
    y.add_argument("--veritabani", default="posta.db")
    y.add_argument("--kullanici", required=True)
    y.add_argument("--eposta", default="", help="yönetici hesabına e-posta adresi (parola kodu için; sonradan panelden de eklenir)")
    y.add_argument("--sifirla", action="store_true",
                   help="var olan kullanıcıya yeni geçici parola üretir (sunucuya erişimi olan kişi yapabilir)")
    y.set_defaults(func=cmd_admin)
    c = sub.add_parser("calistir", help="posta kutusunu sürekli işler (ayarlar panelden okunur)")
    c.add_argument("--veritabani", default="posta.db")
    c.add_argument("--profil", default=os.environ.get("POSTA_PROFIL") or str(ROOT / "profiles" / "vida.yaml"))
    c.add_argument("--sablon", help="şablon dosyası (varsayılan: profildeki veya templates/tr.yaml)")
    c.add_argument("--aralik", type=float, default=30.0, help="tur aralığı, saniye")
    c.add_argument("--bir-tur", action="store_true", help="tek tur çalış ve çık (zamanlayıcı/deneme için)")
    c.set_defaults(func=cmd_run)
    g = sub.add_parser("gizlilik", help="saklama süresi dolanı temizler; --adres ile bir göndericinin tüm verisini siler")
    g.add_argument("--veritabani", default="posta.db")
    g.add_argument("--gun", type=int, help="saklama süresi (boşsa panel ayarı, o da yoksa 30)")
    g.add_argument("--adres", help="bu e-posta adresine ait her kaydı sil")
    g.add_argument("--disa-aktar", metavar="DOSYA", help="silme kayıtlarını (tuzlu özet) dosyaya yaz; yedekle birlikte saklanmaz")
    g.add_argument("--ice-aktar", metavar="DOSYA", help="dosyadaki silme kayıtlarını al")
    g.add_argument("--yeniden-uygula", action="store_true", help="yedekten geri yükleme sonrası silinenleri yeniden sil")
    g.set_defaults(func=cmd_privacy)
    n = sub.add_parser("bildir", help="bildirilmemiş maddeleri webhook'a yollar (zamanlayıcıdan düzenli çalıştırılır)")
    n.add_argument("--veritabani", default="posta.db")
    n.set_defaults(func=cmd_notify)
    s = sub.add_parser("sunucu", help="panelin konuştuğu HTTP API'yi başlatır")
    s.add_argument("--veritabani", default="posta.db")
    s.add_argument("--profil", default=os.environ.get("POSTA_PROFIL") or str(ROOT / "profiles" / "vida.yaml"))
    s.add_argument("--adres", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--guvenli-cerez-kapat", action="store_true",
                   help="yalnız yerel http denemesi için: çerezde Secure işaretini kaldırır")
    s.set_defaults(func=cmd_server)
    b = sub.add_parser("baglayici", help="firmanın stok/ürün programından okuyan bağlayıcıları listeler, dener, ayarlar")
    b.add_argument("islem", choices=["liste", "dene", "ayarla", "durum", "kapat"])
    b.add_argument("--veritabani", default="posta.db")
    b.add_argument("--profil", default=os.environ.get("POSTA_PROFIL") or str(ROOT / "profiles" / "vida.yaml"))
    b.add_argument("--ad", help="bağlayıcı adı (connectors/<ad>.py)")
    b.add_argument("--secenek", action="append", default=[], metavar="AD=DEĞER", help="bağlayıcıya verilen seçenek (birden çok kez)")
    b.add_argument("--urun-aralik", type=int, default=60, help="ürün çekme aralığı, dakika (en az 15)")
    b.add_argument("--stok-aralik", type=int, default=5, help="stok çekme aralığı, dakika (en az 1)")
    b.add_argument("--stok-omru", type=int, default=15, help="stok bu kadar dakikadan eskiyse söylenmez")
    b.add_argument("--otomatik", action="store_true", help="hatasız ürün güncellemesini onaysız uygula")
    b.set_defaults(func=cmd_connector)
    pr = sub.add_parser("profiller", help="hazır sektör profillerini listeler")
    pr.set_defaults(func=cmd_profiles)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
