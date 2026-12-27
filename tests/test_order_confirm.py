"""Aşama 5: sipariş onayı algılama, kart durumu ve teklif geçerlilik süresi ayarı."""


import pytest

from posta.order_confirm import is_order_confirmation
from posta.request import RequestStatus
from tests.test_customer_prices import T0, pipeline_with
from tests.test_pipeline import mail, understanding
from tests.test_quote import KEY, URL, csrf, make_env


def quoted_world(_mid):
    w, p = pipeline_with(None)
    w.model.understand_json = understanding(intent="adet_teklif", asked_price=True,
                                            items=[{"tur": "vida", "cap_mm": "3", "boy_mm": "16", "adet": "100"}])
    return w, p


@pytest.mark.parametrize("text", [
    "Teklifi onaylıyorum.", "Onaylıyoruz, teşekkürler", "Teklifinizi kabul ediyorum", "SİPARİŞ VERELİM", "Tamam, sipariş veriyorum.",
    "Merhaba, teklifinizi kabul ediyoruz. İyi çalışmalar", "onayladım",
])
def test_acik_onay_algilanir(text):
    assert is_order_confirmation(text)


@pytest.mark.parametrize("text", [
    "", "tamam", "teşekkürler", "Onaylıyorum ama adedi 500 yapalım", "Onaylamıyorum", "Kabul etmiyoruz", "İndirim olursa onaylıyorum",
    "Fiyatı biraz düşürebilir misiniz, sonra onaylarım", "Onaylıyor muyuz?", "Siparişi iptal edin", "Onaylıyorum fakat teslimat ne zaman",
    "Düşünüp onaylayacağım", "sipariş vermek istemiyorum", " ".join(["onaylıyorum"] + ["kelime"] * 20),
])
def test_belirsiz_ya_da_olumsuz_onay_sayilmaz(text):
    assert not is_order_confirmation(text)


def test_teklif_verilmis_talepte_onay_karti_siparis_onaylandi_yapar_ve_taslak_birakir():
    w, p = quoted_world("<s1@x>")
    first = p.process(mail("Ali Yılmaz, tel 0532 123 45 67. 3 mm 16 mm paslanmaz vida, 100 adet fiyatı?", mid="<s1@x>"), T0)
    key = w.convs.get_or_create(mail(mid="<s1@x>")).key
    assert first.request is not None
    w.reqs.set_status(key, RequestStatus.QUOTED, T0)
    out = p.process(mail("Teklifinizi onaylıyorum.", mid="<s2@x>", headers={"In-Reply-To": "<s1@x>"}), T0)
    assert w.reqs.get(key)["status"] == "siparis_onaylandi"
    assert out.handoff and out.result.value == "draft" and "ekibimize iletildi" in out.reply_text
    assert any("sipariş insan tarafından teyit" in r for r in out.reasons)


def test_teklif_verilmemis_talepte_onay_sozu_siparis_yapmaz():
    w, p = quoted_world("<s3@x>")
    p.process(mail("Ali Yılmaz, tel 0532 123 45 67. 3 mm 16 mm paslanmaz vida, 100 adet fiyatı?", mid="<s3@x>"), T0)
    key = w.convs.get_or_create(mail(mid="<s3@x>")).key
    p.process(mail("Onaylıyorum.", mid="<s4@x>", headers={"In-Reply-To": "<s3@x>"}), T0)
    assert w.reqs.get(key)["status"] == "yeni"


def test_gecerlilik_suresi_ayari_teklif_metnine_yansir_ve_sinirlari_var():
    from decimal import Decimal as D
    from posta.conversation import ContactInfo
    from posta.request import Request, RequestLine
    from posta.store import SqliteRequestStore
    conn, _, client, _ = make_env([])
    SqliteRequestStore(conn).save(Request(key=KEY, contact=ContactInfo(email="ali@firma.com", name="Ali Yılmaz"),
                                          lines=[RequestLine(description="v", code="V-0316", quantity=D("20"), resolved=True)],
                                          grand_total=None, created=T0.date()), T0)
    assert client.get("/api/quote-settings").json() == {"validity_days": 7, "default": 7}
    assert "7 gün" in client.get(URL).json()["text"]
    assert client.put("/api/quote-settings", json={"validity_days": 14}).status_code == 403            # CSRF
    for bad in (0, 91, -1):
        assert client.put("/api/quote-settings", json={"validity_days": bad}, headers=csrf(client)).status_code == 422
    r = client.put("/api/quote-settings", json={"validity_days": 14}, headers=csrf(client))
    assert r.status_code == 200 and r.json()["validity_days"] == 14
    assert "14 gün" in client.get(URL).json()["text"] and "7 gün" not in client.get(URL).json()["text"]
    assert "settings.quote" in str(client.get("/api/audit").json())
