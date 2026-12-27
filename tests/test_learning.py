"""Devredilenlerden öğrenme: kural tabanlı, modelsiz; çıktıda mail metni yok."""

from datetime import datetime, timedelta, timezone

from posta.company_info import InfoTopic
from posta.db import connect
from posta.learning import REASON, suggestions
from posta.mailqueue import MailQueue
from posta.models import Email
from posta.stats import OutcomeLog

T0 = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)
TOPICS = [InfoTopic("kargo", "Kargo ve teslimat nasıl yapılıyor?"), InfoTopic("iade", "İade koşulları?"),
          InfoTopic("odeme", "Ödeme yöntemleri?", "Havale ve kart.")]


def add(conn, n, subject, text, *, reason=REASON, result="draft", expire=False):
    q = MailQueue(conn)
    email = Email(message_id=f"<m{n}@x>", sender=f"musteri{n}@firma.com", subject=subject, text=text)
    q.enqueue(email, T0)
    mid = conn.execute("SELECT id FROM mails WHERE dedupe_key LIKE ?", (f"%m{n}@x%",)).fetchone()[0]
    OutcomeLog(conn).add(T0 + timedelta(minutes=n), result=result, mail_id=mid, intent="genel_bilgi", reasons=[reason])
    if expire:
        conn.execute("UPDATE mails SET email_json=NULL WHERE id=?", (mid,))


def test_bos_konular_yazilmasi_onerilir_sayiya_gore():
    conn = connect()
    add(conn, 1, "Kargo", "Siparişim kaç günde gelir, KARGO ücreti ne?")
    add(conn, 2, "Teslimat", "Teslimat nasıl oluyor")
    add(conn, 3, "Teslimat süresi", "Kargoya ne zaman verirsiniz")
    add(conn, 4, "İade", "Yanlış ürün geldi, iade etmek istiyorum")
    r = suggestions(conn, T0 - timedelta(days=1), TOPICS)
    assert r["total"] == 4
    assert r["suggestions"] == [{"id": "kargo", "question": "Kargo ve teslimat nasıl yapılıyor?", "count": 3}]   # iade yalnız 1: eşik altı
    assert r["missed"] == [] and r["unmatched"] == 0 and r["expired"] == 0


def test_cevabi_yazili_konu_missed_listesine_duser_ve_diger_nedenler_sayilmaz():
    conn = connect()
    add(conn, 1, "Ödeme", "Havale kabul ediyor musunuz")
    add(conn, 2, "Ödeme", "Taksit var mı? Kredi kartı geçer mi")
    add(conn, 3, "Kargo", "kargo ne zaman", reason="şikayet: insan ilgilenmeli")          # başka neden: sayılmaz
    add(conn, 4, "Merhaba", "İyi günler, bir şey soracaktım", result="draft")               # eşlenmedi
    add(conn, 5, "Hakkında", "Ne iş yaptığınızı öğrenebilir miyim")                         # 'hakkimizda' listede yok -> eşlenmez
    r = suggestions(conn, T0 - timedelta(days=1), TOPICS)
    assert r["total"] == 4 and r["suggestions"] == []
    assert r["missed"] == [{"id": "odeme", "question": "Ödeme yöntemleri?", "count": 2}]
    assert r["unmatched"] == 2


def test_metni_silinen_mail_ayri_sayilir_ve_cikti_metin_icermez():
    conn = connect()
    add(conn, 1, "Kargo", "kargo ücreti", expire=True)
    add(conn, 2, "Kargo", "kargo ne zaman")
    add(conn, 3, "Kargo", "kargo ucreti ne kadar")
    r = suggestions(conn, T0 - timedelta(days=1), TOPICS)
    assert r["expired"] == 1 and r["suggestions"][0]["count"] == 2
    blob = repr(r)
    assert "musteri" not in blob and "ücreti" not in blob and "@" not in blob


def test_donem_disi_ve_bos_veri():
    conn = connect()
    add(conn, 1, "Kargo", "kargo")
    add(conn, 2, "Kargo", "kargo")
    assert suggestions(conn, T0 + timedelta(days=1), TOPICS) == {"total": 0, "suggestions": [], "missed": [], "unmatched": 0, "expired": 0}
    assert suggestions(connect(), T0, TOPICS)["total"] == 0


def test_api_oneri_ucu_oturum_ister_ve_firma_bilgisini_kullanir():
    from fastapi.testclient import TestClient
    from posta.api.app import create_app
    from posta.api.auth import AdminAuth
    from posta.settings_store import generate_master_key
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", "uzun-ve-guclu-parola-1", T0)
    for n in (1, 2, 3):
        add(conn, n, "Kargo", "kargo ne zaman gelir")
    app = create_app(conn, master_key=generate_master_key(), cookie_secure=False, clock=lambda: T0 + timedelta(days=1))
    client = TestClient(app)
    assert client.get("/api/company-info/suggestions").status_code == 401
    client.post("/api/login", json={"username": "yonetici", "password": "uzun-ve-guclu-parola-1"})
    r = client.get("/api/company-info/suggestions?days=30").json()
    assert r["total"] == 3 and [x["id"] for x in r["suggestions"]] == ["kargo"] and r["suggestions"][0]["count"] == 3
    assert client.get("/api/company-info/suggestions?days=0").status_code == 422
