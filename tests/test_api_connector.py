"""Bağlantı API'si: deneme/önizleme, kayıt, şifreli parola, silme, şimdi çek. Parola ne ayara, ne denetim kaydına, ne cevaba girer."""

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from posta.api.app import create_app
from posta.api.auth import AdminAuth
from posta.catalog_manager import ManagedCatalog
from posta.db import connect
from posta.profile import load_profile
from posta.settings_store import generate_master_key

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 26, 10, 0, tzinfo=timezone.utc)
PASSWORD = "uzun-ve-guclu-parola-1"
SECRET = "cok-gizli-db-parolasi-42"

KAYITCI = '''
import json


class Kayitci:
    def __init__(self, options):
        self.options = dict(options)

    def stock(self):
        with open(self.options["cikti"], "w", encoding="utf-8") as fh:
            json.dump(self.options, fh)
        return {"V-0210": 5.0}


def create(options):
    return Kayitci(options)
'''


class Clock:
    def __call__(self):
        return T0


@pytest.fixture()
def env(tmp_path):
    directory = tmp_path / "connectors"
    directory.mkdir()
    (directory / "ornek_stok.py").write_text((ROOT / "connectors" / "ornek_stok.py").read_text(encoding="utf-8"), encoding="utf-8")
    (directory / "kayitci.py").write_text(KAYITCI, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("sahte", ROOT / "scripts" / "sahte_stok_programi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    program = tmp_path / "sahte.db"
    module.olustur(program)
    conn = connect()
    AdminAuth(conn).create_admin("yonetici", PASSWORD, T0)
    cat = ManagedCatalog(load_profile(ROOT / "profiles" / "vida.yaml"), conn)
    app = create_app(conn, catalog=cat, master_key=generate_master_key(), cookie_secure=False, clock=Clock(),
                     environ={"POSTA_BAGLAYICILAR": str(directory)})
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PASSWORD})
    headers = {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}
    return conn, client, headers, program, tmp_path


def _body(program, **extra):
    return {"name": "ornek_stok", "options": {"veritabani": str(program)}, **extra}


def test_oturum_olmadan_erisilmez(env):
    conn, _, _, program, _ = env
    anon = TestClient(create_app(conn, cookie_secure=False, clock=Clock()))
    assert anon.get("/api/connector").status_code == 401
    assert anon.post("/api/connector/test", json=_body(program)).status_code == 401


def test_yazan_uclar_csrf_ister(env):
    _, client, _, program, _ = env
    assert client.post("/api/connector/test", json=_body(program)).status_code == 403
    assert client.put("/api/connector", json=_body(program)).status_code == 403
    assert client.delete("/api/connector").status_code == 403
    assert client.post("/api/connector/run", json={"part": "stock"}).status_code == 403


def test_gorunum_bos(env):
    _, client, _, _, _ = env
    view = client.get("/api/connector").json()
    assert view["config"] is None and view["password_set"] is False and "ornek_stok" in view["available"]
    assert "kod" in view["columns"] and view["secrets_ready"] is True


def test_deneme_onizleme_verir_ve_kaydetmez(env):
    conn, client, h, program, _ = env
    r = client.post("/api/connector/test", json=_body(program), headers=h).json()
    assert r["ok"] is True
    assert r["products"]["total"] == 9 and len(r["products"]["sample"]) == 10 - 1 and "kod" in r["products"]["matched"]
    assert "stok_alani" not in r["products"]["unused"]
    assert r["stock"]["total"] == 9 and r["stock"]["in_stock"] == 8 and len(r["stock"]["sample"]) == 9
    assert client.get("/api/connector").json()["config"] is None  # hiçbir şey kaydedilmedi
    assert conn.execute("SELECT count(*) FROM stock_level").fetchone()[0] == 0


def test_deneme_hatasi_okunur_mesajla_doner(env):
    _, client, h, _, _ = env
    r = client.post("/api/connector/test", json={"name": "ornek_stok", "options": {}}, headers=h).json()
    assert r["ok"] is False and "kurulamadı" in r["message"]
    assert client.post("/api/connector/test", json={"name": "yok_boyle", "options": {}}, headers=h).json()["ok"] is False
    assert client.post("/api/connector/test", json={"name": "Kötü Ad", "options": {}}, headers=h).status_code == 422


def test_parola_ayara_yazilamaz(env):
    _, client, h, program, _ = env
    body = _body(program)
    body["options"]["parola"] = SECRET
    assert client.put("/api/connector", json=body, headers=h).status_code == 422
    assert client.post("/api/connector/test", json=body, headers=h).status_code == 422


def test_kayit_parola_sifreli_ve_hicbir_yerde_acik_degil(env):
    conn, client, h, program, tmp = env
    out = tmp / "alinan.json"
    body = {"name": "kayitci", "options": {"cikti": str(out)}, "password": SECRET, "stock_every": 5}
    view = client.put("/api/connector", json=body, headers=h).json()
    assert view["config"]["name"] == "kayitci" and view["password_set"] is True
    assert SECRET not in json.dumps(view) and "password" not in json.dumps(view["config"])
    # saklama: ayarda yok, denetim kaydında yok, şifreli tabloda düz yok
    for table in ("app_setting", "audit_log"):
        rows = conn.execute(f"SELECT * FROM {table}").fetchall()
        assert rows, table  # tablo gerçekten dolu: sızıntı denetimi boşa geçmesin
        assert SECRET not in json.dumps([[str(c) for c in row] for row in rows]), table
    cipher = bytes(conn.execute("SELECT ciphertext FROM app_secret WHERE name='connector_password'").fetchone()[0])
    assert SECRET.encode() not in cipher
    # çalışma anında bağlayıcıya verilir
    run = client.post("/api/connector/run", json={"part": "stock"}, headers=h).json()
    assert run["status"] == "uygulandi"
    assert json.loads(out.read_text())["parola"] == SECRET


def test_parola_bos_gelirse_kayitli_korunur_ve_deneme_onu_kullanir(env):
    _, client, h, _, tmp = env
    out = tmp / "alinan.json"
    client.put("/api/connector", json={"name": "kayitci", "options": {"cikti": str(out)}, "password": SECRET}, headers=h)
    client.put("/api/connector", json={"name": "kayitci", "options": {"cikti": str(out)}, "stock_every": 10}, headers=h)
    assert client.get("/api/connector").json()["password_set"] is True
    client.post("/api/connector/test", json={"name": "kayitci", "options": {"cikti": str(out)}}, headers=h)
    assert json.loads(out.read_text())["parola"] == SECRET


def test_parola_ana_anahtar_yoksa_saklanmaz(env, tmp_path):
    conn, _, _, program, _ = env
    app = create_app(conn, catalog=ManagedCatalog(load_profile(ROOT / "profiles" / "vida.yaml"), conn), master_key="",
                     cookie_secure=False, clock=Clock(), environ={"POSTA_BAGLAYICILAR": str(tmp_path / "connectors")})
    client = TestClient(app)
    client.post("/api/login", json={"username": "yonetici", "password": PASSWORD})
    h = {"X-CSRF-Token": client.get("/api/me").json()["csrf_token"]}
    r = client.put("/api/connector", json=_body(program, password="x"), headers=h)
    assert r.status_code == 503


def test_kaydet_sil_ve_denetim(env):
    conn, client, h, program, _ = env
    view = client.put("/api/connector", json=_body(program, password="abc"), headers=h).json()
    assert view["config"]["options"] == {"veritabani": str(program)}
    assert client.delete("/api/connector", headers=h).json()["config"] is None
    assert client.get("/api/connector").json()["password_set"] is False
    assert client.delete("/api/connector", headers=h).status_code == 404
    log = [r["action"] for r in client.get("/api/audit").json()]
    assert "connector.set" in log


def test_simdi_cek_urun_ve_stok(env):
    _, client, h, program, _ = env
    assert client.post("/api/connector/run", json={"part": "stock"}, headers=h).status_code == 409  # ayar yok
    client.put("/api/connector", json=_body(program), headers=h)
    stock = client.post("/api/connector/run", json={"part": "stock"}, headers=h).json()
    assert stock["status"] == "uygulandi"
    products = client.post("/api/connector/run", json={"part": "products"}, headers=h).json()
    assert products["status"] in ("bekliyor", "uygulandi", "degisiklik_yok")
    assert client.post("/api/connector/run", json={"part": "baska"}, headers=h).status_code == 422


def test_gecersiz_aralik_422(env):
    _, client, h, program, _ = env
    assert client.put("/api/connector", json=_body(program, stock_every=0), headers=h).status_code == 422
    assert client.put("/api/connector", json=_body(program, products_every=5), headers=h).status_code == 422


# --- sütun eşleme sihirbazı -------------------------------------------------------------------

SAHTE_SQL = '''
class SahteSql:
    dialect = "postgres"

    def __init__(self, options):
        self.options = dict(options)

    def schema(self):
        return [
            {"key": "urun", "schema": "public", "table": "urun", "columns": [
                {"name": n, "type": "text"} for n in ("kod", "tur", "fiyat", "cap_mm")]},
            {"key": "depo", "schema": "public", "table": "depo", "columns": [
                {"name": n, "type": "numeric"} for n in ("kod", "eldeki", "rezerve")]},
        ]


def create(options):
    return SahteSql(options)
'''


@pytest.fixture()
def sihirbaz(env):
    conn, client, h, program, tmp = env
    (tmp / "connectors" / "sahte_sql.py").write_text(SAHTE_SQL, encoding="utf-8")
    return client, h


def test_sema_listeler_ve_oneri_verir(sihirbaz):
    client, h = sihirbaz
    r = client.post("/api/connector/schema", json={"name": "sahte_sql", "options": {}}, headers=h).json()
    assert r["ok"] and r["dialect"] == "postgres" and [t["key"] for t in r["tables"]] == ["urun", "depo"]
    assert r["suggest"]["products"]["table"] == "urun" and r["suggest"]["products"]["columns"]["birim_fiyat"] == {"column": "fiyat"}
    assert r["suggest"]["stock"] == {"table": "depo", "code": "kod", "quantity": "eldeki", "reserved": "rezerve", "sellable": False}
    assert "kod" in r["columns"]


def test_sema_desteklemeyen_baglayici_okunur_mesaj_verir(env):
    _, client, h, program, _ = env
    r = client.post("/api/connector/schema", json=_body(program), headers=h).json()
    assert r["ok"] is False and "desteklemiyor" in r["message"]


def test_sorgu_uretir_ve_kaydetmez(sihirbaz):
    client, h = sihirbaz
    body = {"name": "sahte_sql", "options": {}, "products": {"table": "urun", "columns": {"kod": {"column": "kod"}, "birim_fiyat": {"column": "fiyat"}, "para_birimi": {"value": "TL"}}},
            "stock": {"table": "depo", "code": "kod", "quantity": "eldeki", "reserved": "rezerve"}}
    r = client.post("/api/connector/build", json=body, headers=h).json()
    assert r["ok"] and r["urun_sorgusu"].startswith('SELECT "kod" AS "kod", "fiyat" AS "birim_fiyat", \'TL\' AS "para_birimi" FROM "public"."urun"')
    assert r["stok_sorgusu"] == 'SELECT "kod", SUM(COALESCE("eldeki", 0) - COALESCE("rezerve", 0)) FROM "public"."depo" GROUP BY "kod"'
    assert client.get("/api/connector").json()["config"] is None


def test_gecersiz_eslesme_422(sihirbaz):
    client, h = sihirbaz
    ok_stock = {"table": "depo", "code": "kod", "quantity": "eldeki"}
    cases = [
        {"products": {"table": "urun", "columns": {"kod": {"column": 'kod"; DROP TABLE urun; --'}}}},
        {"stock": {**ok_stock, "table": 'depo"; DROP TABLE x; --'}},
        {"stock": {**ok_stock, "quantity": "yok"}},
        {},
    ]
    for extra in cases:
        r = client.post("/api/connector/build", json={"name": "sahte_sql", "options": {}, **extra}, headers=h)
        assert r.status_code == 422, extra


def test_sorgusuz_kayit_ve_deneme_reddedilir(sihirbaz):
    client, h = sihirbaz
    assert client.put("/api/connector", json={"name": "sahte_sql", "options": {}}, headers=h).status_code == 422
    r = client.post("/api/connector/test", json={"name": "sahte_sql", "options": {}}, headers=h).json()
    assert r["ok"] is False and "sorgu" in r["message"]


def test_sihirbaz_uclari_csrf_ister(sihirbaz):
    client, _ = sihirbaz
    assert client.post("/api/connector/schema", json={"name": "sahte_sql", "options": {}}).status_code == 403
    assert client.post("/api/connector/build", json={"name": "sahte_sql", "options": {}}).status_code == 403


# --- stok gösterimi ayarı ---------------------------------------------------------------------

def test_stok_gosterimi_varsayilan_bant_ve_degistirilir(env):
    conn, client, h, _, _ = env
    view = client.get("/api/stock-display").json()
    assert view["mode"] == "bant" and view["low"] == 10 and [m["id"] for m in view["modes"]] == ["kesin", "bant", "soyleme"]
    assert client.put("/api/stock-display", json={"mode": "kesin", "low": 25}, headers=h).json()["mode"] == "kesin"
    assert client.get("/api/stock-display").json()["low"] == 25
    from posta.settings_store import SettingsStore
    assert SettingsStore(conn, "").stock_display() == ("kesin", 25.0)  # çalıştırıcının okuduğu yer
    assert any(r["action"] == "settings.stock_display" for r in client.get("/api/audit").json())


@pytest.mark.parametrize("body", [{"mode": "uydurma", "low": 10}, {"mode": "bant", "low": 0}, {"mode": "bant", "low": -3}, {"mode": "bant", "low": 1e12}])
def test_stok_gosterimi_gecersiz_422(env, body):
    _, client, h, _, _ = env
    assert client.put("/api/stock-display", json=body, headers=h).status_code == 422


def test_stok_gosterimi_csrf_ve_oturum(env):
    conn, client, _, _, _ = env
    assert client.put("/api/stock-display", json={"mode": "kesin", "low": 5}).status_code == 403
    anon = TestClient(create_app(conn, cookie_secure=False, clock=Clock()))
    assert anon.get("/api/stock-display").status_code == 401


def test_bozuk_kayit_varsayilana_doner(env):
    conn, _, _, _, _ = env
    from posta.settings_store import SettingsStore
    s = SettingsStore(conn, "")
    for bad in ("{bozuk", '{"mode": "x"}', '{"mode": "bant", "low": -1}', "[]", "5"):
        s.put("stock_display", bad)
        assert s.stock_display() == ("bant", 10.0), bad


# --- hazır program şablonları ------------------------------------------------------------------

SEMALI = '''
class Semali:
    dialect = "postgres"

    def __init__(self, options):
        pass

    def schema(self):
        return [
            {"key": "stoklar", "schema": "public", "table": "stoklar", "columns": [{"name": "stok_kodu", "type": "text"}, {"name": "grup", "type": "text"}]},
            {"key": "bakiye", "schema": "public", "table": "bakiye", "columns": [{"name": n, "type": "numeric"} for n in ("stok_kodu", "miktar")]},
        ]


def create(options):
    return Semali(options)
'''
SABLON = """id: deneme_programi
ad: Deneme programı
veritabani: postgres
durum: dogrulanmadi
dogrulama: Belgeden yazıldı, gerçek şemaya karşı denenmedi.
urunler:
  tablo: STOKLAR
  sutunlar: {kod: STOK_KODU, tur: GRUP, malzeme: YOK_BOYLE_SUTUN}
stok: {tablo: BAKIYE, kod: STOK_KODU, miktar: MIKTAR}
"""


@pytest.fixture()
def sablonlu(env, tmp_path):
    conn, client, headers, program, base = env
    (base / "connectors" / "semali.py").write_text(SEMALI, encoding="utf-8")
    folder = tmp_path / "sablonlar"
    folder.mkdir()
    (folder / "deneme_programi.yaml").write_text(SABLON, encoding="utf-8")
    (folder / "mysql_icin.yaml").write_text(SABLON.replace("deneme_programi", "mysql_icin").replace("veritabani: postgres", "veritabani: mysql"), encoding="utf-8")
    app = create_app(conn, catalog=ManagedCatalog(load_profile(ROOT / "profiles" / "vida.yaml"), conn), master_key=generate_master_key(), cookie_secure=False,
                     clock=Clock(), environ={"POSTA_BAGLAYICILAR": str(base / "connectors"), "POSTA_PROGRAM_SABLONLARI": str(folder)})
    c = TestClient(app)
    c.post("/api/login", json={"username": "yonetici", "password": PASSWORD})
    return conn, c, {"X-CSRF-Token": c.get("/api/me").json()["csrf_token"]}


def test_sema_cevabi_yalniz_uygun_veritabani_sablonlarini_listeler(sablonlu):
    _, client, h = sablonlu
    r = client.post("/api/connector/schema", json={"name": "semali", "options": {}}, headers=h).json()
    assert r["ok"] is True and [t["id"] for t in r["templates"]] == ["deneme_programi"]
    assert r["templates"][0]["status"] == "dogrulanmadi" and "denenmedi" in r["templates"][0]["verification"]


def test_sablon_gercek_semaya_uygulanir_eksikler_bildirilir_ve_kaydedilmez(sablonlu):
    conn, client, h = sablonlu
    r = client.post("/api/connector/template", json={"name": "semali", "options": {}, "template": "deneme_programi"}, headers=h).json()
    assert r["ok"] is True and r["template"]["id"] == "deneme_programi"
    assert r["suggest"]["products"] == {"table": "stoklar", "columns": {"kod": {"column": "stok_kodu"}, "tur": {"column": "grup"}}}
    assert r["suggest"]["stock"] == {"table": "bakiye", "code": "stok_kodu", "quantity": "miktar", "reserved": None}
    assert any("YOK_BOYLE_SUTUN" in m for m in r["missing"])
    assert client.get("/api/connector").json()["config"] is None
    assert conn.execute("SELECT count(*) FROM audit_log WHERE action='connector.template'").fetchone()[0] == 1


def test_sablon_yanlis_veritabani_ve_bilinmeyen_ad_ve_yetki(sablonlu):
    _, client, h = sablonlu
    mysql = client.post("/api/connector/template", json={"name": "semali", "options": {}, "template": "mysql_icin"}, headers=h).json()
    assert mysql["ok"] is False and "mysql" in mysql["message"]
    assert client.post("/api/connector/template", json={"name": "semali", "options": {}, "template": "yok_boyle"}, headers=h).status_code == 404
    assert client.post("/api/connector/template", json={"name": "semali", "options": {}, "template": "../etc"}, headers=h).status_code == 404
    assert client.post("/api/connector/template", json={"name": "semali", "options": {}, "template": "deneme_programi"}).status_code == 403
