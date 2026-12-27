"""Ölçüm raporu: bir haftalık kayıttan kategori, konu, neden ve giden cevap akıbeti sayımları. Yalnız sayım; kalite iddiası yok."""

from datetime import datetime, timedelta, timezone

from posta.db import connect
from posta.mail_io import OutgoingMail, SimulatedMailbox
from posta.measure import report
from posta.outbox import Outbox
from posta.stats import OutcomeLog

T0 = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)  # pazartesi


def out(i):
    return OutgoingMail(f"m{i}@firma.com", "Re: x", "Merhaba", {"In-Reply-To": f"<a{i}@x>"}, f"<o{i}@x>")


def seed(conn):
    """Bir haftalık sahte kayıt; her mailin bilinen bir sonu var."""
    log, box, sim = OutcomeLog(conn), Outbox(conn), SimulatedMailbox()
    n = iter(range(1, 1000))

    def mail(day, result, intent="", handoff=False, reasons=(), outbox=None):
        i = next(n)
        at = T0 + timedelta(days=day, minutes=i)
        log.add(at, result=result, mail_id=i, intent=intent, handoff=handoff, reasons=list(reasons))
        if outbox == "auto_sent":
            box.add_auto(out(i), at, 0, mail_id=i)
            box.flush(sim, at)
        elif outbox == "auto_cancel":
            eid = box.add_auto(out(i), at, 10**7, mail_id=i)
            box.cancel(eid, at)
        elif outbox == "auto_wait":
            box.add_auto(out(i), at, 10**7, mail_id=i)
        elif outbox == "draft_sent":
            eid = box.add_draft(out(i), at, list(reasons), mail_id=i)
            box.approve(eid, at)
            box.flush(sim, at)
        elif outbox == "draft_discard":
            eid = box.add_draft(out(i), at, list(reasons), mail_id=i)
            box.discard(eid, at)
        elif outbox == "draft_wait":
            box.add_draft(out(i), at, list(reasons), mail_id=i)

    for _ in range(3): mail(0, "auto", "stok_ozellik", outbox="auto_sent")
    mail(1, "auto", "stok_ozellik", outbox="auto_cancel")
    mail(1, "auto", "fiyat", outbox="auto_wait")
    mail(2, "draft", "fiyat", reasons=["fiyat sorusu insana"], outbox="draft_sent")
    mail(2, "draft", "fiyat", reasons=["fiyat sorusu insana"], outbox="draft_discard")
    mail(3, "draft", "sikayet", reasons=["şikayet"], outbox="draft_wait")
    mail(3, "draft", "adet_teklif", handoff=True, reasons=["teklif; insana düştü"], outbox="draft_wait")
    mail(4, "silent", "", reasons=["insan devraldı"])
    mail(4, "handed_off", "", handoff=True, reasons=["model yanıt vermedi"])
    mail(5, "auto", "genel_bilgi", handoff=True, reasons=["not düştü"], outbox="auto_sent")
    mail(5, "skipped", "", reasons=["ön eleme: newsletter"])
    mail(5, "skipped", "", reasons=["ön eleme: auto_reply"])
    mail(6, "rate_limited", "", reasons=["hız sınırı"])
    mail(-3, "auto", "fiyat", outbox="auto_sent")     # dönem dışı (önceki hafta)
    mail(8, "draft", "fiyat", reasons=["sonraki hafta"], outbox="draft_wait")  # dönem dışı (sonraki hafta)


def week(conn):
    return report(conn, T0, T0 + timedelta(days=7))


def test_kategoriler_birbirini_disar_ve_toplam_tutar():
    conn = connect(); seed(conn)
    r = week(conn)
    assert r["mails"] == 15  # dönem dışındaki 2 mail sayılmaz
    assert r["totals"] == {"otomatik": 5, "taslak": 3, "insana": 4, "elenen": 3}
    assert r["needs_reply"] == 12 and sum(r["totals"].values()) == r["mails"]
    assert r["insana_detail"] == {"silent": 1, "handed_off": 1, "auto_ve_insana": 1, "taslak_ve_insana": 1}


def test_en_cok_insana_kalan_konular_ve_neden_on_eleme_haric():
    conn = connect(); seed(conn)
    r = week(conn)
    topics = {t["intent"]: t for t in r["topics"]}
    assert topics["fiyat"] == {"intent": "fiyat", "total": 3, "otomatik": 1, "taslak": 2, "insana": 0}
    assert topics["stok_ozellik"]["taslak"] == 0 and topics["stok_ozellik"]["otomatik"] == 4
    assert r["topics"][0]["intent"] == "fiyat"  # insana kalan (taslak + insana) en çok olan başta
    assert "-" in topics and topics["-"]["insana"] == 2  # niyeti çıkmayan mailler gizlenmez
    reasons = {x["reason"]: x["count"] for x in r["reasons"]}
    assert reasons["fiyat sorusu insana"] == 2 and "ön eleme: newsletter" not in reasons and "hız sınırı" not in reasons
    assert "not düştü" in reasons  # cevapla birlikte insana düşenin nedeni de listelenir


def test_giden_cevabin_akibeti_iptal_onay_silme_bekleme():
    conn = connect(); seed(conn)
    f = week(conn)["fate"]
    assert f["auto"] == {"sent": 4, "cancelled": 1, "pending": 1, "sending": 0, "failed": 0, "none": 0}
    assert f["draft"] == {"sent": 1, "cancelled": 1, "pending": 2, "sending": 0, "failed": 0, "none": 0}


def test_giden_kaydi_olmayan_ve_cok_kayitli_mail_sayiyi_bozmaz():
    conn = connect()
    log, box = OutcomeLog(conn), Outbox(conn)
    log.add(T0, result="auto", mail_id=1, intent="fiyat")                      # giden kaydı yok
    log.add(T0, result="auto", mail_id=2, intent="fiyat")
    box.add_auto(out(2), T0, 0, mail_id=2)
    box.add_auto(out(3), T0, 0, mail_id=2)                                     # aynı mail için iki giden kaydı
    r = week(conn)
    assert r["mails"] == 2 and r["totals"]["otomatik"] == 2
    assert r["fate"]["auto"]["none"] == 1 and r["fate"]["auto"]["pending"] == 1


def test_bos_donem_ve_sinirlar():
    conn = connect()
    r = report(conn, T0)
    assert r["mails"] == 0 and r["needs_reply"] == 0 and r["topics"] == [] and r["reasons"] == []
    seed(conn)
    assert report(conn, T0 + timedelta(days=7), T0 + timedelta(days=7))["mails"] == 0   # boş aralık
    assert report(conn, T0)["mails"] == 16                                              # until yok: sonrası dahil, önceki hafta hariç


# --- haftalık özet ---------------------------------------------------------------------------------------------------

def test_son_tam_hafta_pazartesiden_pazartesiye():
    from posta.measure import last_full_week
    monday = T0.replace(hour=0)
    assert last_full_week(monday + timedelta(days=7, hours=1)) == (monday, monday + timedelta(days=7))             # sonraki pazartesi sabahı
    assert last_full_week(monday + timedelta(days=9, hours=15)) == (monday, monday + timedelta(days=7))           # çarşamba
    assert last_full_week(monday + timedelta(days=13, hours=23)) == (monday, monday + timedelta(days=7))          # pazar gecesi
    assert last_full_week(monday + timedelta(days=6, hours=20))[0] == monday - timedelta(days=7)                  # hafta henüz bitmedi


def test_haftalik_metin_sayilari_karsilastirir_ve_kisisel_veri_icermez():
    from posta.measure import weekly
    conn = connect(); seed(conn)
    w = weekly(conn, T0 + timedelta(days=7, hours=1))
    text = w["text"]
    assert w["start"] == "2026-12-21" and w["end"] == "2026-12-27" and w["current"]["mails"] == 15 and w["previous"]["mails"] == 1
    assert "İşlenen mail: 15 (önceki hafta 1, +14)" in text
    assert "Size kalan: 4" in text and "doğru olup olmadığını göstermez" in text
    assert "Size en çok kalan konular: fiyat (2)" in text
    assert "@" not in text and "firma.com" not in text  # adres/ad yok


def test_bos_hafta_metni():
    from posta.measure import weekly
    assert "işlenen mail yok" in weekly(connect(), T0 + timedelta(days=8))["text"]


def test_isci_ozeti_haftada_bir_kez_yollar_hata_olursa_saat_sonra_dener():
    from posta.measure import WEEKLY_LAST, WEEKLY_SETTING
    from tests.test_worker import make_worker  # noqa: PLC0415
    sent, status = [], [500]

    def transport(url, headers, body, timeout):
        sent.append(body)
        return status[0], b""

    worker, clock = make_worker()
    worker.provider_transport = transport
    worker.settings.set_webhook("https://hooks.example.com/x")
    seed(worker.conn)
    monday = T0 + timedelta(days=7, hours=1)

    clock.now = monday
    worker._weekly(monday)
    assert sent == []                                     # ayar kapalı
    worker.settings.put(WEEKLY_SETTING, "1")
    worker._weekly(monday)
    assert len(sent) == 1 and worker.settings.get(WEEKLY_LAST) == ""        # 500: işaretlenmedi
    worker._weekly(monday + timedelta(minutes=30))
    assert len(sent) == 1                                 # bir saat dolmadan yeniden denemez
    status[0] = 200
    worker._weekly(monday + timedelta(hours=1, minutes=1))
    assert len(sent) == 2 and worker.settings.get(WEEKLY_LAST) == "2026-12-21"
    worker._weekly(monday + timedelta(days=2))
    assert len(sent) == 2                                 # aynı hafta için ikinci kez gitmez
    worker._weekly(monday + timedelta(days=7))
    assert len(sent) == 3                                 # ertesi hafta yeni özet


def _api():
    from fastapi.testclient import TestClient
    from posta.api.app import create_app
    from posta.api.auth import AdminAuth
    from posta.settings_store import generate_master_key
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", "uzun-ve-guclu-parola-1", T0)
    app = create_app(conn, master_key=generate_master_key(), cookie_secure=False, clock=lambda: T0 + timedelta(days=7, hours=1))
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": "uzun-ve-guclu-parola-1"})
    return conn, client, {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}


def test_api_olcum_ve_haftalik_uclari():
    conn, client, h = _api()
    seed(conn)
    m = client.get("/api/measure?days=30").json()
    assert m["totals"]["otomatik"] == 6 and m["mails"] == 16    # son 30 gün: önceki haftanınki dahil, "şimdi"den sonraki mail hariç
    w = client.get("/api/measure/weekly").json()
    assert w["start"] == "2026-12-21" and w["mails"] == 15 and w["enabled"] is False and "haftalık özet" in w["text"]
    from fastapi.testclient import TestClient
    from posta.api.app import create_app
    assert TestClient(create_app(conn, cookie_secure=False)).get("/api/measure/weekly").status_code == 401


def test_api_haftalik_ozet_acmak_icin_webhook_gerekir_ve_csrf_ister():
    _, client, h = _api()
    assert client.put("/api/settings/weekly-summary", json={"enabled": True}).status_code == 403
    r = client.put("/api/settings/weekly-summary", headers=h, json={"enabled": True})
    assert r.status_code == 409 and "webhook" in r.json()["detail"]
    assert client.put("/api/settings/weekly-summary", headers=h, json={"enabled": False}).json() == {"enabled": False}
    client.put("/api/settings/webhook", headers=h, json={"url": "https://hooks.example.com/x"})
    assert client.put("/api/settings/weekly-summary", headers=h, json={"enabled": True}).json() == {"enabled": True}
    assert client.get("/api/measure/weekly").json()["enabled"] is True
