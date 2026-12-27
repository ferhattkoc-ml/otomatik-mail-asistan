"""Teklif taslağı (Aşama 5): talep kartından kodla hesaplanan, onayla giden teklif."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth
from posta.catalog_manager import ManagedCatalog
from posta.conversation import ContactInfo
from posta.db import connect
from posta.outbox import Outbox, OutboxKind, OutboxStatus
from posta.profile import load_profile
from posta.request import Request, RequestLine, RequestStatus
from posta.store import SqliteRequestStore
from tests.test_api import PASSWORD, T0, Clock, login

ROOT = Path(__file__).resolve().parent.parent
KEY = "<k1@x>"


def line(code="V-0210", qty="1000", resolved=True):
    return RequestLine(description="vida", code=code, quantity=Decimal(qty), resolved=resolved)


def make_env(lines=None, email="ali@firma.com", company="Örnek A.Ş.", status=RequestStatus.NEW):
    conn, clock = connect(), Clock()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    cat = ManagedCatalog(load_profile(ROOT / "profiles" / "vida.yaml"), conn)
    client = TestClient(create_app(conn, catalog=cat, cookie_secure=False, clock=clock))   # ayar tablosu uygulama kurulunca oluşur
    if company:
        conn.execute("INSERT INTO app_setting(key, value) VALUES ('company_name', ?)", (company,))
        conn.commit()
    login(client)
    lines = lines if lines is not None else [line("V-0210", "1000"), line("V-0316", "20")]
    SqliteRequestStore(conn).save(Request(key=KEY, contact=ContactInfo(email=email, name="Ali Yılmaz"), lines=lines, grand_total=None,
                                          created=date(2026, 12, 25), status=status), T0)
    if status is not RequestStatus.NEW:
        SqliteRequestStore(conn).set_status(KEY, status, T0)
    return conn, clock, client, cat


def csrf(client):
    return {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}


URL = f"/api/requests/{KEY}/quote"


def test_onizleme_rakamlari_katalogdan_kodla_hesaplar():
    _, _, client, _ = make_env()
    q = client.get(URL).json()
    assert q["ok"] and q["problems"] == [] and q["to"] == "ali@firma.com"
    assert [ln["total"] for ln in q["lines"]] == ["450,00 TL + %20 KDV", "24,00 TL + %20 KDV"]
    assert q["grand_total"] == "474,00 TL + %20 KDV"
    assert "Merhaba Ali Yılmaz," in q["text"] and "1. " in q["text"] and "Genel toplam: 474,00 TL + %20 KDV." in q["text"]
    assert "7 gün geçerlidir" in q["text"] and "Örnek A.Ş." in q["text"]
    assert "V-0210" in q["text"] and "1.000 adet" in q["text"]


def test_taslak_olusur_onaylaninca_talep_teklif_verildi_olur():
    conn, _, client, _ = make_env()
    r = client.post(URL, headers=csrf(client))
    assert r.status_code == 200 and r.json()["ok"]
    entry = Outbox(conn).get(r.json()["outbox_id"])
    assert entry.kind is OutboxKind.DRAFT and entry.status is OutboxStatus.PENDING and entry.conv_key == KEY
    assert entry.mail.to == "ali@firma.com" and "Auto-Submitted" not in entry.mail.headers
    assert entry.mail.headers["In-Reply-To"] == KEY and "teklif taslağı" in entry.reasons
    assert entry.mail.body == r.json()["text"]
    assert client.get(f"/api/requests/{KEY}").json()["status"] == "yeni"              # onaylanana kadar durum değişmez
    assert client.post(f"/api/outbox/{entry.id}/approve", headers=csrf(client)).status_code == 200
    assert client.get(f"/api/requests/{KEY}").json()["status"] == "teklif_verildi"


def test_ayni_talep_icin_ikinci_taslak_reddedilir_silinince_yeniden_olur():
    conn, _, client, _ = make_env()
    first = client.post(URL, headers=csrf(client)).json()["outbox_id"]
    assert client.post(URL, headers=csrf(client)).status_code == 409
    client.post(f"/api/outbox/{first}/discard", headers=csrf(client))
    assert client.post(URL, headers=csrf(client)).status_code == 200


def test_cozulmemis_kalem_varsa_hic_teklif_kurulmaz():
    conn, _, client, _ = make_env([line("V-0210", "10"), RequestLine(description="titanyum", resolved=False, note="katalogda eşleşme yok")])
    q = client.get(URL).json()
    assert not q["ok"] and q["text"] == "" and "çözülmemiş" in q["problems"][0]
    r = client.post(URL, headers=csrf(client))
    assert r.status_code == 409 and Outbox(conn).list() == []


def test_katalogda_artik_olmayan_kod_ve_gecersiz_adet_reddedilir():
    _, _, client, _ = make_env([line("YOK-9", "5")])
    assert "artık katalogda yok" in client.get(URL).json()["problems"][0]
    _, _, client, _ = make_env([line("V-0210", "0")])
    assert "adet geçersiz" in client.get(URL).json()["problems"][0]


def test_eski_talepte_ham_adet_yoksa_teklif_kurulmaz():
    conn, _, client, _ = make_env()
    import json
    row = conn.execute("SELECT data FROM requests WHERE key=?", (KEY,)).fetchone()
    data = json.loads(row["data"])
    for ln in data["lines"]:
        ln.pop("quantity_value")
    conn.execute("UPDATE requests SET data=? WHERE key=?", (json.dumps(data), KEY))
    conn.commit()
    assert "adet okunamadı" in client.get(URL).json()["problems"][0]


def test_eski_katalogda_teklif_kurulmaz():
    _, clock, client, _ = make_env()
    clock.now = T0 + timedelta(days=90)
    login(client)                                    # oturum süresi de dolmuştur
    q = client.get(URL).json()
    assert not q["ok"] and "katalog güncel değil" in q["problems"][0]


def test_karttaki_fiyat_degistiyse_guncel_fiyat_kullanilir_ve_uyari_gelir():
    conn, _, client, cat = make_env()
    import json
    data = json.loads(conn.execute("SELECT data FROM requests WHERE key=?", (KEY,)).fetchone()["data"])
    data["lines"][0]["unit_price"] = "0,10 TL + %20 KDV"
    conn.execute("UPDATE requests SET data=? WHERE key=?", (json.dumps(data), KEY))
    conn.commit()
    q = client.get(URL).json()
    assert q["ok"] and q["lines"][0]["unit_price"] == "0,45 TL + %20 KDV"
    assert any("güncel fiyattan farklıydı" in w for w in q["warnings"])


def test_stok_yetersizse_uyari_verir_ama_teklif_kurulur():
    _, _, client, _ = make_env([line("V-0210", "999999")])
    q = client.get(URL).json()
    assert q["ok"] and any("stok yetersiz" in w for w in q["warnings"])


def test_firma_adi_yoksa_kapanmis_ya_da_adressiz_talepte_taslak_olmaz():
    _, _, client, _ = make_env(company="")
    assert client.get(URL).status_code == 409
    _, _, client, _ = make_env(status=RequestStatus.CLOSED)
    assert client.post(URL, headers=csrf(client)).status_code == 409
    _, _, client, _ = make_env(email="")
    assert client.post(URL, headers=csrf(client)).status_code == 409


def test_giris_ve_csrf_gerekir():
    _, _, client, _ = make_env()
    assert client.post(URL).status_code == 403
    client.cookies.clear()
    assert client.get(URL).status_code == 401
    assert client.post(URL).status_code == 401


def test_tek_kalemde_genel_toplam_yazilmaz():
    _, _, client, _ = make_env([line("V-0210", "10")])
    q = client.get(URL).json()
    assert q["ok"] and q["grand_total"] is None and "Genel toplam" not in q["text"]


# --- taslak metnini düzenleme ---------------------------------------------------------------------------------------------


def _draft(client):
    return client.post(URL, headers=csrf(client)).json()["outbox_id"]


def test_taslak_metni_duzenlenir_ve_duzenlenmis_metin_gider():
    from posta.mail_io import SimulatedMailbox
    conn, _, client, _ = make_env()
    entry_id = _draft(client)
    r = client.put(f"/api/outbox/{entry_id}/body", json={"body": "Merhaba Ali,\r\n\r\nTeklifimiz ektedir.   \n"}, headers=csrf(client))
    assert r.status_code == 200 and r.json()["body"] == "Merhaba Ali,\n\nTeklifimiz ektedir."
    assert r.json()["reasons"].count("metin elle düzenlendi") == 1
    client.put(f"/api/outbox/{entry_id}/body", json={"body": "ikinci"}, headers=csrf(client))
    assert Outbox(conn).get(entry_id).reasons.count("metin elle düzenlendi") == 1             # işaret yinelenmez
    client.post(f"/api/outbox/{entry_id}/approve", headers=csrf(client))
    box = SimulatedMailbox()
    Outbox(conn).flush(box, T0 + timedelta(seconds=5))
    assert [m.body for m in box.sent] == ["ikinci"]


def test_duzenleme_korumalari():
    conn, _, client, _ = make_env()
    entry_id = _draft(client)
    url = f"/api/outbox/{entry_id}/body"
    assert client.put(url, json={"body": "x"}).status_code == 403                              # CSRF
    assert client.put(url, json={"body": "   \n "}, headers=csrf(client)).status_code == 422   # boş
    assert client.put(url, json={"body": "a" * 20001}, headers=csrf(client)).status_code == 422
    assert client.put("/api/outbox/9999/body", json={"body": "x"}, headers=csrf(client)).status_code == 404
    client.post(f"/api/outbox/{entry_id}/approve", headers=csrf(client))
    assert client.put(url, json={"body": "x"}, headers=csrf(client)).status_code == 409        # onaylanmış taslak değişmez
    assert "x" not in [r["new"] for r in client.get("/api/audit").json() if r["action"] == "outbox.edit"]


def test_duzenleme_denetim_kaydina_metin_yazmaz():
    _, _, client, _ = make_env()
    entry_id = _draft(client)
    client.put(f"/api/outbox/{entry_id}/body", json={"body": "gizli müşteri metni"}, headers=csrf(client))
    rows = [r for r in client.get("/api/audit").json() if r["action"] == "outbox.edit"]
    assert len(rows) == 1 and "gizli" not in str(rows[0]) and rows[0]["new"].endswith("karakter")
