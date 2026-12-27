"""Müşteri hafızası: kayıt, tekrar yazan müşteri, süre dolumu (180 gün), gönderici silme, API. Mail ve cevap metni tutulmaz."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth
from posta.db import connect
from posta.mail_io import SimulatedMailbox
from posta.memory import DEFAULT_MEMORY_DAYS, CustomerMemory, validate_days
from posta.models import Email
from posta.retention import Retention
from posta.settings_store import generate_master_key
from tests.test_worker import GOOD_AUTH, Model, make_worker

T0 = datetime(2026, 12, 21, 9, 0, tzinfo=timezone.utc)


def test_kayit_ilk_ve_tekrar_yazis_sayilari_toplar():
    mem = CustomerMemory(connect())
    assert mem.record("Ali@Musteri.com", T0, intent="stok_ozellik", codes=["V-0316", "V-0316"], request_key="t1")
    assert mem.record("ali@musteri.com", T0 + timedelta(days=3), intent="fiyat", codes=["V-0316", "S-0006"], request_key="t1")
    assert mem.record("ali@musteri.com", T0 + timedelta(days=5), intent="fiyat", request_key="t2")
    m = mem.get("ALI@musteri.com")
    assert m.mails == 3 and m.first_at < m.last_at
    assert m.topics == {"stok_ozellik": 1, "fiyat": 2}
    assert m.products == {"V-0316": 2, "S-0006": 1}          # aynı maildeki tekrar bir sayılır
    assert m.requests == ["t1", "t2"]


@pytest.mark.parametrize("bad", ["", "ali", "a b@c.com", "@x.com", "ali@", "a@b@c.com", "x" * 80 + "@c.com"])
def test_gecersiz_adres_hafiza_olusturmaz(bad):
    mem = CustomerMemory(connect())
    assert mem.record(bad, T0, intent="fiyat") is False and mem.list() == []


def test_sinirlar_urun_ve_talep_listesi_kirpilir():
    mem = CustomerMemory(connect())
    for i in range(30):
        mem.record("a@b.com", T0, codes=[f"K-{i:02d}", "SIK"], request_key=f"t{i}")
    m = mem.get("a@b.com")
    assert len(m.products) == 20 and m.products["SIK"] == 30      # en sık geçen kalır
    assert len(m.requests) == 20 and m.requests[-1] == "t29" and "t0" not in m.requests


def test_liste_son_yazisa_gore_ve_arama_ozel_karakterleri_kacirir():
    mem = CustomerMemory(connect())
    mem.record("eski@a.com", T0)
    mem.record("yeni@b.com", T0 + timedelta(days=1))
    mem.record("x_y@c.com", T0 + timedelta(days=2))
    assert [m.address for m in mem.list()] == ["x_y@c.com", "yeni@b.com", "eski@a.com"]
    assert [m.address for m in mem.list("b.com")] == ["yeni@b.com"]
    assert [m.address for m in mem.list("_")] == ["x_y@c.com"]     # '_' joker değil
    assert mem.list("%") == []


def test_180_gunu_dolan_kayit_temizlenir_digeri_kalir():
    conn = connect()
    mem = CustomerMemory(conn)
    mem.record("eski@a.com", T0)
    mem.record("taze@a.com", T0 + timedelta(days=100))
    now = T0 + timedelta(days=DEFAULT_MEMORY_DAYS + 1)
    assert mem.purge(now) == 1
    assert [m.address for m in mem.list()] == ["taze@a.com"]
    with pytest.raises(ValueError):
        validate_days(0)


def test_genel_temizlik_hafiza_icin_ayri_sureyi_kullanir():
    conn = connect()
    mem = CustomerMemory(conn)
    mem.record("a@a.com", T0)
    now = T0 + timedelta(days=40)                      # mail süresi (30) doldu, hafıza süresi (180) dolmadı
    Retention(conn).purge_expired(now, 30, 180)
    assert mem.get("a@a.com") is not None
    Retention(conn).purge_expired(now, 30, 20)         # hafıza süresi 20 gün olunca silinir
    assert mem.get("a@a.com") is None
    mem.record("b@a.com", T0)
    Retention(conn).purge_expired(now, 30)             # hafıza süresi verilmezse dokunulmaz
    assert mem.get("b@a.com") is not None


def test_gonderici_silme_hafizayi_da_siler_ve_silme_kaydi_geri_yuklemede_uygular():
    conn = connect()
    mem = CustomerMemory(conn)
    mem.record("ali@musteri.com", T0, intent="fiyat", codes=["V-1"])
    mem.record("veli@musteri.com", T0)
    ret = Retention(conn)
    counts = ret.forget_sender("Ali@musteri.com", T0)
    assert counts.memory == 1 and mem.get("ali@musteri.com") is None and mem.get("veli@musteri.com") is not None
    mem.record("ali@musteri.com", T0)                   # yedekten geri gelmiş gibi
    ret.apply_tombstones()
    assert mem.get("ali@musteri.com") is None and mem.get("veli@musteri.com") is not None


def test_calistirici_gercek_musteriyi_isler_otomatik_maili_atlar():
    box = SimulatedMailbox()
    worker, clock = make_worker(box=box, model=Model())
    box.deliver(Email(message_id="<c1@x>", sender="ali@musteri.com", sender_name="Ali", subject="Stok",
                      text="3 mm 16 mm paslanmaz vida var mı?", headers=GOOD_AUTH))
    box.deliver(Email(message_id="<c2@x>", sender="bulten@firma.com", subject="Haber", text="bülten",
                      headers={**GOOD_AUTH, "List-Unsubscribe": "<mailto:x@y.com>", "Precedence": "bulk"}))
    worker.tick()
    mem = CustomerMemory(worker.conn)
    m = mem.get("ali@musteri.com")
    assert m is not None and m.mails == 1 and m.topics == {"stok_ozellik": 1} and "V-0316" in m.products
    assert mem.get("bulten@firma.com") is None                      # ön elemeye takılan hafızaya girmez
    blob = json.dumps(m.__dict__, ensure_ascii=False)
    assert "paslanmaz vida var mı" not in blob                      # mail metni tutulmaz


def test_hat_calismayip_mail_devredilince_de_gonderici_hafizaya_girer():
    box = SimulatedMailbox()
    worker, clock = make_worker(box=box, model=Model())
    runner, _ = worker.build_runner(T0)
    email = Email(message_id="<h1@x>", sender="veli@musteri.com", sender_name="Veli", subject="Stok", text="vida var mı", headers=GOOD_AUTH)
    mail_id = runner.queue.enqueue(email, T0).id
    runner._hand_off(mail_id, email, "model yanıt vermedi", T0)
    m = CustomerMemory(worker.conn).get("veli@musteri.com")
    assert m is not None and m.mails == 1 and m.topics == {} and m.products == {}


@pytest.fixture()
def api():
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", "uzun-ve-guclu-parola-1", T0)
    app = create_app(conn, master_key=generate_master_key(), cookie_secure=False, clock=lambda: T0 + timedelta(days=10))
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": "uzun-ve-guclu-parola-1"})
    return conn, client, {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}


def test_api_liste_ayrinti_ve_oturum(api):
    conn, client, h = api
    mem = CustomerMemory(conn)
    mem.record("ali@musteri.com", T0, intent="fiyat", codes=["V-0316"], request_key="gorusme-1")
    mem.record("ali@musteri.com", T0 + timedelta(days=1), intent="stok_ozellik", codes=["V-0316", "S-0006"])
    listing = client.get("/api/customers").json()
    assert listing["memory_days"] == 180 and listing["items"][0]["address"] == "ali@musteri.com" and listing["items"][0]["mails"] == 2
    d = client.get("/api/customers/detail", params={"address": "ALI@musteri.com"}).json()
    assert d["products"][0] == {"code": "V-0316", "count": 2} and d["topics"] == {"fiyat": 1, "stok_ozellik": 1}
    assert d["requests"] == [{"key": "gorusme-1", "status": "", "created_at": 0, "exists": False}]   # talep kaydı silinmiş olabilir
    assert client.get("/api/customers/detail", params={"address": "yok@x.com"}).status_code == 404
    assert client.get("/api/customers?q=musteri").json()["items"][0]["address"] == "ali@musteri.com"
    anon = TestClient(create_app(conn, cookie_secure=False))
    assert anon.get("/api/customers").status_code == 401 and anon.get("/api/customers/detail?address=a@b.com").status_code == 401


def test_api_hafiza_suresi_ayari_denetlenir_ve_gizlilik_silmesi_hafizayi_siler(api):
    conn, client, h = api
    CustomerMemory(conn).record("ali@musteri.com", T0)
    assert client.put("/api/privacy/memory-days", json={"days": 90}).status_code == 403       # CSRF
    assert client.put("/api/privacy/memory-days", headers=h, json={"days": 0}).status_code == 422
    assert client.put("/api/privacy/memory-days", headers=h, json={"days": 90}).json() == {"memory_days": 90}
    assert client.get("/api/privacy").json()["memory_days"] == 90
    assert client.post("/api/privacy/forget", headers=h, json={"email": "ali@musteri.com"}).status_code == 200
    assert client.get("/api/customers").json()["items"] == []
    audit = " ".join(str(dict(r)) for r in conn.execute("SELECT * FROM audit_log"))
    assert "ali@musteri.com" not in audit
