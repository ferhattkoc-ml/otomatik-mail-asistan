"""Web formu kanalı (Aşama 7): açma/kapama, Origin, doğrulama, hız sınırı, tuzak alanı ve cevabın taslak olması."""

import pytest

from posta.mailqueue import MailQueue
from posta.web_form import FormError, build_email, normalize_origin, normalize_origins
from tests.test_customer_prices import T0, pipeline_with
from tests.test_quote import csrf, make_env

URL = "/api/public/web-form"
SITE = "https://firma.com"
BODY = {"name": "Ali Yılmaz", "email": "ali@musteri.com", "message": "3 mm 16 mm paslanmaz vida var mı?"}


def open_form(client, origins=(SITE,)):
    r = client.put("/api/web-form-settings", json={"enabled": True, "origins": list(origins)}, headers=csrf(client))
    assert r.status_code == 200, r.text


def test_kapaliyken_404_ve_yonetici_ayari_olmadan_gonderim_yok():
    conn, _, client, _ = make_env([])
    assert client.post(URL, json=BODY, headers={"Origin": SITE}).status_code == 404
    assert MailQueue(conn).counts().get("queued", 0) == 0


def test_ayar_dogrulama_ve_yetki():
    _, _, client, _ = make_env([])
    h = csrf(client)
    assert client.put("/api/web-form-settings", json={"enabled": True, "origins": []}, headers=h).status_code == 422
    assert client.put("/api/web-form-settings", json={"enabled": True, "origins": ["*"]}, headers=h).status_code == 422
    assert client.put("/api/web-form-settings", json={"enabled": True, "origins": ["firma"]}, headers=h).status_code == 422
    assert client.put("/api/web-form-settings", json={"enabled": False, "origins": []}, headers=h).status_code == 200
    r = client.put("/api/web-form-settings", json={"enabled": True, "origins": ["HTTPS://Firma.com/iletisim/", SITE]}, headers=h)
    assert r.json() == {"enabled": True, "origins": [SITE]}                                    # küçük harf, yol atılır, yinelenen tek
    assert "settings.web_form" in str(client.get("/api/audit").json())
    client.cookies.clear()
    assert client.get("/api/web-form-settings").status_code == 401                              # panel ucu girişsiz kapalı


def test_gecerli_gonderim_kuyruga_girer_ve_cors_basligi_doner():
    conn, _, client, _ = make_env([])
    open_form(client)
    client.cookies.clear()                                                                       # ziyaretçi: oturumsuz
    pre = client.options(URL, headers={"Origin": SITE})
    assert pre.status_code == 204 and pre.headers["access-control-allow-origin"] == SITE
    r = client.post(URL, json=BODY, headers={"Origin": SITE})
    assert r.status_code == 200 and r.json() == {"ok": True} and r.headers["access-control-allow-origin"] == SITE
    q = MailQueue(conn)
    assert q.counts().get("queued") == 1
    mail = q.claim(T0).email
    assert mail.sender == "ali@musteri.com" and mail.sender_name == "Ali Yılmaz" and mail.text == BODY["message"]
    assert mail.header("X-Posta-Kanal") == "web-formu" and not mail.header("Authentication-Results")


def test_tanimsiz_origin_ve_originsiz_istek_reddedilir():
    conn, _, client, _ = make_env([])
    open_form(client)
    assert client.post(URL, json=BODY, headers={"Origin": "https://kotu.com"}).status_code == 403
    assert client.post(URL, json=BODY).status_code == 403
    assert client.options(URL, headers={"Origin": "https://kotu.com"}).status_code == 403
    assert MailQueue(conn).counts().get("queued", 0) == 0


@pytest.mark.parametrize("patch", [{"email": "gecersiz"}, {"email": "a@b"}, {"email": "a b@c.com"}, {"message": "  "}, {"message": "x" * 5001}])
def test_gecersiz_alanlar_422(patch):
    conn, _, client, _ = make_env([])
    open_form(client)
    r = client.post(URL, json={**BODY, **patch}, headers={"Origin": SITE})
    assert r.status_code == 422 and MailQueue(conn).counts().get("queued", 0) == 0


def test_tuzak_alani_dolu_ise_sessizce_atilir():
    conn, _, client, _ = make_env([])
    open_form(client)
    r = client.post(URL, json={**BODY, "website": "http://spam.example"}, headers={"Origin": SITE})
    assert r.status_code == 200 and r.json() == {"ok": True} and MailQueue(conn).counts().get("queued", 0) == 0


def test_hiz_siniri_istemci_basina_5_saatte():
    conn, _, client, _ = make_env([])
    open_form(client)
    codes = [client.post(URL, json=BODY, headers={"Origin": SITE}).status_code for _ in range(7)]
    assert codes == [200] * 5 + [429] * 2 and MailQueue(conn).counts().get("queued") == 5


def test_baslik_enjeksiyonu_ve_kontrol_karakterleri_temizlenir():
    m = build_email("Ali\r\nBcc: x@y.com\x00", "ali@musteri.com", "merhaba\x07 dünya")
    assert "\n" not in m.sender_name and "\x00" not in m.sender_name and "\x07" not in m.text
    assert m.headers == {"X-Posta-Kanal": "web-formu"}
    for bad in ("a@b.com\r\nBcc: x@y.com", "ali@musteri.com, veli@x.com"):
        with pytest.raises(FormError):
            build_email("A", bad, "merhaba dünya")
    assert normalize_origin("https://Firma.com:8443/yol?x=1") == "https://firma.com:8443"
    with pytest.raises(FormError):
        normalize_origins(["javascript:alert(1)"])


def test_form_cevabi_asla_kendiliginden_gitmez_taslak_olur():
    w, p = pipeline_with(None)
    mail = build_email("Ali Yılmaz", "ali@firma.com", "3 mm 16 mm paslanmaz vida var mı?")
    out = p.process(mail, T0)
    assert out.result.value == "draft" and any("gönderen" in r or "doğrula" in r for r in out.reasons), out.reasons
