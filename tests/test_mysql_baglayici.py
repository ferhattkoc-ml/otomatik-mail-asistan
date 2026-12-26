"""connectors/mysql.py: sorgu denetimi, adres denetimi, bağlantı ayarları, okuma. Sürücü sahtelenir; gerçek veritabanı testi isteğe bağlıdır."""

from __future__ import annotations

import datetime
import importlib.util
import os
import sys
import types
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("posta_connector_mysql_test", ROOT / "connectors" / "mysql.py")
my = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(my)

TEMEL = {"host": "127.0.0.1", "veritabani": "stok", "kullanici": "okur", "stok_sorgusu": "SELECT kod, miktar FROM t"}


def _opts(**extra):
    return {**TEMEL, **extra}


# --- sorgu ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("sql", ["SELECT 1", "  select kod, 1 from t;  ", "WITH a AS (SELECT 1) SELECT * FROM a"])
def test_tek_select_kabul(sql):
    assert my.tek_select(sql).lower().startswith(("select", "with"))


@pytest.mark.parametrize("sql", [
    "", "DELETE FROM t", "UPDATE t SET a=1", "SELECT 1; DROP TABLE t", "DROP TABLE t",
    "SELECT * FROM t INTO OUTFILE '/tmp/x'", "select * from t into  dumpfile '/tmp/x'",
])
def test_tek_select_red(sql):
    with pytest.raises(my.SorguHatasi):
        my.tek_select(sql)


# --- adres ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("ip", ["169.254.169.254", "fe80::1", "224.0.0.1", "0.0.0.0", "::ffff:169.254.169.254", "240.0.0.1"])
def test_adres_reddedilir(ip):
    with pytest.raises(my.AdresReddedildi):
        my.guvenli_adres("x", resolve=lambda h: [ip])


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "10.1.2.3", "192.168.1.20", "8.8.8.8"])
def test_adres_kabul(ip):
    assert my.guvenli_adres("x", resolve=lambda h: [ip]) == ip


def test_adres_cozulemezse_reddedilir():
    with pytest.raises(my.AdresReddedildi):
        my.guvenli_adres("x", resolve=lambda h: [])


# --- ayarlar -------------------------------------------------------------------------------------

def test_ayar_gecerli_ve_yalniz_tanimli_yontem_var():
    c = my.create(_opts(port="3307", parola_ortam="PAROLA_X", sslmode="require"))
    assert c.port == 3307 and callable(c.stock) and c.products is None
    u = my.create({"host": "h", "veritabani": "d", "kullanici": "u", "urun_sorgusu": "SELECT 1"})
    assert callable(u.products) and u.stock is None


@pytest.mark.parametrize("degisiklik", [
    {"host": "a b"}, {"veritabani": "x;y"}, {"kullanici": ""}, {"port": "abc"}, {"port": "0"}, {"parola_ortam": "a b"},
    {"sslmode": "prefer"}, {"sslmode": "verify-full"}, {"stok_sorgusu": "DELETE FROM t"}, {"stok_sorgusu": ""},
])
def test_ayar_gecersiz(degisiklik):
    with pytest.raises((my.AyarHatasi, my.SorguHatasi)):
        my.create(_opts(**degisiklik))


def test_parola_seceneginin_kendisi_gorunmez():
    c = my.create(_opts(parola="gizli"))
    assert "gizli" not in repr(c) and "gizli" not in str(c.__dict__.get("password_env"))


# --- sahte sürücü --------------------------------------------------------------------------------

class _Imlec:
    def __init__(self, state):
        self._s = state
        self.description = None

    def __enter__(self): return self
    def __exit__(self, *a): return False

    def execute(self, sql):
        self._s.executed.append(sql)
        if not sql.startswith("SET "):
            self.description = [(c,) for c in self._s.columns]
            self._rows = list(self._s.rows)

    def fetchmany(self, n):
        out, self._rows = self._rows[:n], self._rows[n:]
        return out


class _Baglanti:
    def __init__(self, state):
        self._s, self.closed = state, False

    def cursor(self): return _Imlec(self._s)
    def close(self): self.closed = True


@pytest.fixture
def sahte(monkeypatch):
    state = types.SimpleNamespace(kwargs=None, conn=None, columns=["kod", "miktar"], rows=[], executed=[])

    def connect(**kwargs):
        state.kwargs = kwargs
        state.conn = _Baglanti(state)
        return state.conn

    cursors = types.SimpleNamespace(SSCursor=object)
    monkeypatch.setitem(sys.modules, "pymysql", types.SimpleNamespace(connect=connect, cursors=cursors))
    monkeypatch.setitem(sys.modules, "pymysql.cursors", cursors)
    monkeypatch.setattr(my, "_cozumle", lambda host: ["127.0.0.1"])
    return state


def test_oturum_salt_okunur_ve_denetlenen_ipye(sahte, monkeypatch):
    monkeypatch.setenv("PAROLA_X", "p")
    sahte.rows = [("A", 5)]
    my.create(_opts(host="db.ic", parola_ortam="PAROLA_X")).stock()
    k = sahte.kwargs
    assert k["host"] == "127.0.0.1" and k["password"] == "p" and "ssl" not in k  # yerel adreste varsayılan: şifresiz
    assert sahte.executed[0] == "SET SESSION TRANSACTION READ ONLY" and "max_execution_time" in sahte.executed[1]
    assert sahte.conn.closed


def test_uzak_adreste_ssl_zorunlu(sahte, monkeypatch):
    monkeypatch.setattr(my, "_cozumle", lambda host: ["10.0.0.9"])
    with pytest.raises(my.AyarHatasi):
        my.create(_opts(host="db.ic", sslmode="disable")).stock()
    sahte.rows = [("A", 1)]
    my.create(_opts(host="db.ic")).stock()
    assert sahte.kwargs["ssl"] == {"check_hostname": False} and sahte.kwargs["host"] == "10.0.0.9"


def test_verify_full_ad_ile_baglanir_ve_ca_ister(sahte, monkeypatch):
    monkeypatch.setattr(my, "_cozumle", lambda host: ["10.0.0.9"])
    sahte.rows = [("A", 1)]
    my.create(_opts(host="db.ic", sslmode="verify-full", ssl_ca="/etc/ca.pem")).stock()
    assert sahte.kwargs["host"] == "db.ic" and sahte.kwargs["ssl"] == {"ca": "/etc/ca.pem", "check_hostname": True}


def test_panel_parolasi_ortam_degiskenine_tercih_edilir(sahte, monkeypatch):
    monkeypatch.setenv("PAROLA_X", "ortamdan")
    sahte.rows = [("A", 1)]
    my.create(_opts(parola="panelden", parola_ortam="PAROLA_X")).stock()
    assert sahte.kwargs["password"] == "panelden"


def test_parola_ortam_tanimsizsa_hata(sahte, monkeypatch):
    monkeypatch.delenv("YOK_PAROLA", raising=False)
    with pytest.raises(my.AyarHatasi):
        my.create(_opts(parola_ortam="YOK_PAROLA")).stock()


def test_ayar_komutu_hata_verirse_baglanti_kapanir(sahte, monkeypatch):
    sahte.rows = [("A", 1)]

    def bozuk(self, sql):
        raise RuntimeError("x")
    monkeypatch.setattr(_Imlec, "execute", bozuk)
    with pytest.raises(RuntimeError):
        my.create(_opts()).stock()
    assert sahte.conn.closed


def test_stok_degerleri(sahte):
    sahte.rows = [("A", Decimal("12.5")), ("B", None), ("C", -4), (" D ", 3)]
    assert my.create(_opts()).stock() == {"A": 12.5, "B": 0.0, "C": 0.0, "D": 3.0}


def test_stok_tekrarli_kod_bozuk_miktar_ve_sutun_sayisi(sahte):
    sahte.rows = [("A", 1), ("A", 2)]
    with pytest.raises(my.StokVerisiGecersiz):
        my.create(_opts()).stock()
    sahte.rows = [("A", "çok")]
    with pytest.raises(my.StokVerisiGecersiz):
        my.create(_opts()).stock()
    sahte.columns, sahte.rows = ["kod", "a", "b"], [("A", 1, 2)]
    with pytest.raises(my.SorguHatasi):
        my.create(_opts()).stock()


def test_urunlerde_ondalik_tarih_ve_bayt_metne_cevrilir(sahte):
    sahte.columns, sahte.rows = ["kod", "birim_fiyat", "guncelleme", "tur"], [("A", Decimal("0.4500"), datetime.date(2026, 12, 26), b"vida")]
    c = my.create({"host": "127.0.0.1", "veritabani": "d", "kullanici": "u", "urun_sorgusu": "SELECT 1"})
    assert list(c.products()) == [{"kod": "A", "birim_fiyat": "0.4500", "guncelleme": "2026-12-26", "tur": "vida"}]


def test_satir_siniri(sahte, monkeypatch):
    monkeypatch.setattr(my, "MAX_ROWS", 3)
    sahte.rows = [(str(i), 1) for i in range(4)]
    with pytest.raises(my.SatirSiniriAsildi):
        my.create(_opts()).stock()


def test_surucu_yoksa_anlasilir_hata(monkeypatch):
    monkeypatch.setitem(sys.modules, "pymysql", None)
    with pytest.raises(my.SurucuYok):
        my.create(_opts()).stock()


# --- gerçek veritabanı (isteğe bağlı) ------------------------------------------------------------

@pytest.mark.skipif(not os.environ.get("STOK_DB_OKUR_PAROLA"), reason="sahte MySQL stok veritabanı açık değil (scripts/sahte_stok_mysql)")
def test_gercek_mysql_okuma_ve_yazma_reddi():
    pymysql = pytest.importorskip("pymysql")
    base = {"host": "127.0.0.1", "port": "3307", "veritabani": "stok", "kullanici": "stok_okur", "parola_ortam": "STOK_DB_OKUR_PAROLA"}
    try:
        stok = my.create({**base, "stok_sorgusu": "SELECT kod, SUM(eldeki - rezerve) FROM depo_stok GROUP BY kod"}).stock()
    except pymysql.err.OperationalError:
        pytest.skip("veritabanına ulaşılamadı")
    assert len(stok) == 9 and all(v >= 0 for v in stok.values())
