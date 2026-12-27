"""Müşteriye özel fiyat (Aşama 6): tanım, eşleşme, fiyat çözümü, doğrulanmamış göndericiye liste fiyatı, teklif."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from posta.catalog import Item, Price
from posta.customer_prices import CustomerPrices, PriceError, parse_discount, parse_prices, resolve
from posta.db import connect
from posta.models import Email
from posta.pipeline import Pipeline
from tests.test_pipeline import ScriptedModel, World, mail, understanding

T0 = datetime(2026, 12, 25, 10, 0, tzinfo=timezone.utc)
ITEM = Item(code="V-1", values={}, price=Price(Decimal("1.20"), "TL", "haric", Decimal("20")))


def make(name="Firma A", matches=("ali@firma.com",), discount="10", prices="", codes=None, prices_obj=None):
    cp = prices_obj or CustomerPrices(connect())
    return cp, cp.save(None, name=name, matches=list(matches), discount=discount, prices_text=prices, known_codes=codes, now=T0)


# --- tanım ve doğrulama ----------------------------------------------------------------------------------------------------


def test_iskonto_ve_fiyat_ayrisma_kurallari():
    assert parse_discount("10") == Decimal("10") and parse_discount("7,5 %") == Decimal("7.5") and parse_discount("") is None
    for bad in ("0", "-5", "91", "abc", "1,234"):
        with pytest.raises(PriceError):
            parse_discount(bad)
    assert parse_prices("V-1;0,40\n\nV-2;1.5", {"V-1", "V-2"}) == {"V-1": Decimal("0.40"), "V-2": Decimal("1.5")}
    for bad, why in (("V-1", "biçiminde"), ("V-1;abc", "biçiminde"), ("V-1;0", "sıfırdan"), ("V-1;1,234", "biçiminde"),
                     ("YOK;1", "katalogda"), ("V-1;1\nV-1;2", "iki kez")):
        with pytest.raises(PriceError, match=why):
            parse_prices(bad, {"V-1"})


def test_eslesme_kurallari_ucretsiz_posta_alani_tanimlanamaz():
    with pytest.raises(PriceError, match="herkese açık"):
        make(matches=("@gmail.com",))
    with pytest.raises(PriceError, match="geçersiz"):
        make(matches=("ali",))
    with pytest.raises(PriceError, match="en az bir"):
        make(matches=("  ",))
    _, c = make(matches=("Ali@Firma.com", "@kurum.com.tr", "ali@firma.com"))
    assert c.matches == ("ali@firma.com", "@kurum.com.tr")                    # küçük harfe çevrilir, yinelenen atılır
    with pytest.raises(PriceError, match="iskonto yüzdesi ya da"):
        make(discount="", prices="")


def test_ayni_adres_iki_tanimda_olamaz_ve_tam_adres_alan_adindan_once_gelir():
    cp, a = make(name="Alan adı", matches=("@firma.com",), discount="5")
    _, b = make(name="Tek kişi", matches=("ali@firma.com",), discount="15", prices_obj=cp)
    assert cp.match("ali@firma.com").id == b.id and cp.match("veli@firma.com").id == a.id and cp.match("x@baska.com") is None
    assert cp.match("ali@FIRMA.com").id == b.id and cp.match("gecersiz") is None
    with pytest.raises(PriceError, match="zaten başka"):
        make(name="Çakışan", matches=("@firma.com",), discount="1", prices_obj=cp)
    cp.save(a.id, name="Alan adı", matches=["@firma.com"], discount="6", prices_text="", known_codes=None, now=T0)   # kendi tanımını güncelleyebilir
    assert cp.get(a.id).discount == Decimal("6")
    assert cp.delete(b.id) and cp.get(b.id) is None and cp.match("ali@firma.com").id == a.id


# --- fiyat çözümü ----------------------------------------------------------------------------------------------------------


def test_ozel_fiyat_iskontodan_once_gelir_ve_iki_ondalia_yuvarlanir():
    _, c = make(discount="10", prices="V-1;1,00")
    price, special = resolve(c, ITEM)
    assert special and price.amount == Decimal("1.00") and (price.currency, price.vat_status, price.vat_rate) == ("TL", "haric", Decimal("20"))
    _, d = make(discount="10")
    price, special = resolve(d, ITEM)
    assert special and price.amount == Decimal("1.08")                           # 1,20 x 0,90
    _, e = make(discount="12,5")
    assert resolve(e, ITEM)[0].amount == Decimal("1.05")                         # 1,05 tam
    odd = Item(code="V-2", values={}, price=Price(Decimal("0.45"), "TL", "haric", Decimal("20")))
    assert resolve(d, odd)[0].amount == Decimal("0.41")                          # 0,405 -> 0,41 (yarım yukarı), toplam bu fiyatla hesaplanır


def test_tanim_yoksa_ya_da_fiyat_ayni_ise_liste_fiyati_ve_liste_fiyati_yoksa_fiyat_yok():
    assert resolve(None, ITEM) == (ITEM.price, False)
    _, same = make(discount="", prices="V-1;1,20")
    assert resolve(same, ITEM) == (ITEM.price, False)
    _, other = make(discount="", prices="V-9;0,50")
    assert resolve(other, ITEM) == (ITEM.price, False)
    nop = Item(code="V-1", values={}, price=None)
    _, c = make(discount="", prices="V-1;0,50")
    assert resolve(c, nop) == (None, False)                                       # liste fiyatı yoksa özel fiyat da uydurulmaz


# --- boru hattı ------------------------------------------------------------------------------------------------------------


def pipeline_with(cp):
    w = World(ScriptedModel(understanding(asked_price=True)))
    p = Pipeline(w.profile, w.tpl, w.catalog, w.model, conversations=w.convs, requests=w.reqs, outbox=w.outbox, limiter=w.limiter,
                 config=w.cfg, prices=cp)
    return w, p


FAILED_AUTH = {"Authentication-Results": "mx.firma.com; spf=fail; dkim=fail; dmarc=fail"}


def test_dogrulanmis_tanimli_musteriye_ozel_fiyat_gider_toplam_tutar():
    cp, c = make(discount="10")
    w, p = pipeline_with(cp)
    w.model.understand_json = understanding(intent="adet_teklif", asked_price=True,
                                            items=[{"tur": "vida", "cap_mm": "3", "boy_mm": "16", "adet": "1000"}])
    out = p.process(mail("Ali Yılmaz, tel 0532 123 45 67. 3 mm 16 mm paslanmaz vida, 1000 adet fiyatı nedir?", mid="<o1@x>"), T0)
    assert "Size özel birim fiyat: 1,08 TL + %20 KDV." in out.reply_text and "1,20 TL" not in out.reply_text
    assert "1.000 adet için toplam: 1.080,00 TL + %20 KDV." in out.reply_text         # birim fiyat x adet tutuyor
    assert out.request is not None and out.request.price_customer == c.id
    assert out.request.lines[0].unit_price.amount == Decimal("1.08")


def test_tanimsiz_ve_dogrulanamayan_gondericiye_liste_fiyati_gider():
    cp, _ = make(matches=("ali@firma.com",), discount="10")
    w, p = pipeline_with(cp)
    other = p.process(mail("3 mm 16 mm paslanmaz vida fiyatı?", mid="<o2@x>", sender="veli@baska.com"), T0)
    assert "Birim fiyat: 1,20 TL + %20 KDV." in other.reply_text and "Size özel" not in other.reply_text
    spoof = p.process(mail("3 mm 16 mm paslanmaz vida fiyatı?", mid="<o3@x>", headers=FAILED_AUTH), T0)   # ali@firma.com ama doğrulanamadı
    assert "Birim fiyat: 1,20 TL + %20 KDV." in spoof.reply_text and "Size özel" not in spoof.reply_text
    assert "1,08" not in spoof.reply_text
    no_auth = Email(message_id="<o4@x>", sender="ali@firma.com", sender_name="Ali", subject="Stok", text="3 mm 16 mm paslanmaz vida fiyatı?")
    unknown = p.process(no_auth, T0)                                                                       # kimlik bilgisi hiç yok
    assert "Size özel" not in unknown.reply_text
    for o in (other, spoof, unknown):
        assert o.request is None or o.request.price_customer is None


def test_ozel_fiyat_yoksa_pipeline_degismeden_calisir():
    w = World(ScriptedModel(understanding(asked_price=True)))
    out = w.pipeline.process(mail(), T0)
    assert "Birim fiyat: 1,20 TL" in out.reply_text


def test_cilali_metinde_ozel_fiyat_rakami_korunur():
    cp, _ = make(discount="10")
    w = World(ScriptedModel(understanding(asked_price=True), polish="echo"))
    w.cfg.polish = True
    p = Pipeline(w.profile, w.tpl, w.catalog, w.model, conversations=w.convs, requests=w.reqs, outbox=w.outbox, limiter=w.limiter,
                 config=w.cfg, prices=cp)
    out = p.process(mail("3 mm 16 mm paslanmaz vida fiyatı?", mid="<o5@x>"), T0)
    assert "1,08 TL" in out.reply_text and out.polished


# --- yönetim ucu ve teklif -------------------------------------------------------------------------------------------------

from tests.test_quote import KEY, URL, csrf, make_env  # noqa: E402

BODY = {"name": "Örnek Müşteri", "matches": ["ali@firma.com"], "discount": "10", "prices_text": "V-0316;1,00"}


def test_yonetim_ucu_olusturma_guncelleme_silme_ve_denetim():
    conn, _, client, _ = make_env()
    assert client.post("/api/customer-prices", json=BODY).status_code == 403                       # CSRF
    r = client.post("/api/customer-prices", json=BODY, headers=csrf(client))
    assert r.status_code == 200 and r.json()["price_count"] == 1 and r.json()["prices_text"] == "V-0316;1,00"
    cid = r.json()["id"]
    assert [c["id"] for c in client.get("/api/customer-prices").json()] == [cid]
    r = client.put(f"/api/customer-prices/{cid}", json={**BODY, "discount": "", "prices_text": "V-0210;0,40"}, headers=csrf(client))
    assert r.status_code == 200 and r.json()["prices_text"] == "V-0210;0,40" and r.json()["discount"] == ""
    assert client.put("/api/customer-prices/999", json=BODY, headers=csrf(client)).status_code == 404
    assert client.delete(f"/api/customer-prices/{cid}", headers=csrf(client)).status_code == 200
    assert client.delete(f"/api/customer-prices/{cid}", headers=csrf(client)).status_code == 404
    audit = str(client.get("/api/audit").json())
    assert "customer_price.create" in audit and "1,00" not in audit and "firma.com" not in audit and "Örnek Müşteri" not in audit


def test_yonetim_ucu_gecersiz_tanimlari_reddeder():
    _, _, client, _ = make_env()
    h = csrf(client)
    for patch, why in (({"prices_text": "YOK-1;1,00"}, "katalogda"), ({"matches": ["@gmail.com"]}, "herkese açık"), ({"discount": "95"}, "iskonto"),
                       ({"discount": "", "prices_text": ""}, "iskonto yüzdesi ya da"), ({"name": "  "}, "ad boş")):
        r = client.post("/api/customer-prices", json={**BODY, **patch}, headers=h)
        assert r.status_code == 422 and why in r.json()["detail"], (patch, r.text)
    assert client.get("/api/customer-prices").json() == []
    client.cookies.clear()
    assert client.get("/api/customer-prices").status_code == 401


def test_teklif_talepteki_musteriye_ozel_fiyati_kullanir():
    from decimal import Decimal as D
    conn, _, client, _ = make_env([])
    from posta.conversation import ContactInfo
    from posta.request import Request, RequestLine
    from posta.store import SqliteRequestStore
    cid = client.post("/api/customer-prices", json=BODY, headers=csrf(client)).json()["id"]
    SqliteRequestStore(conn).save(Request(key=KEY, contact=ContactInfo(email="ali@firma.com", name="Ali Yılmaz"),
                                          lines=[RequestLine(description="v", code="V-0316", quantity=D("20"), resolved=True)],
                                          grand_total=None, created=T0.date(), price_customer=cid), T0)
    q = client.get(URL).json()
    assert q["ok"] and q["lines"][0]["unit_price"] == "1,00 TL + %20 KDV" and q["lines"][0]["total"] == "20,00 TL + %20 KDV"
    assert "size özel tanımlı fiyatlardır" in q["text"]
    assert any("farklıydı" in w for w in q["warnings"]) is False                                 # karttaki fiyat yoksa uyarı yok
    client.delete(f"/api/customer-prices/{cid}", headers=csrf(client))                          # tanım silinince liste fiyatı + uyarı
    q = client.get(URL).json()
    assert q["lines"][0]["unit_price"] == "1,20 TL + %20 KDV" and any("artık yok" in w for w in q["warnings"])
    assert "size özel" not in q["text"]
