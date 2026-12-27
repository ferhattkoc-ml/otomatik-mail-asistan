"""connectors/mssql.py: sorgu denetimi, adres denetimi, bağlantı ayarları, okuma. Sürücü sahtelenir; gerçek veritabanı testi isteğe bağlıdır."""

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
_spec = importlib.util.spec_from_file_location("posta_connector_mssql_test", ROOT / "connectors" / "mssql.py")
ms = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ms)

TEMEL = {"host": "127.0.0.1", "veritabani": "stok", "kullanici": "okur", "stok_sorgusu": "SELECT kod, miktar FROM dbo.t"}


def _opts(**extra):
    return {**TEMEL, **extra}


# --- sorgu ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "SELECT 1", "  select kod, 1 from dbo.t;  ", "WITH a AS (SELECT 1 AS x) SELECT * FROM a",
    "SELECT [into], [update] FROM [dbo].[t]",                    # köşeli parantezli ad yasak sözcük sayılmaz
    "SELECT kod, 'delete; drop' AS metin FROM t",                # metin değerindeki sözcük ve noktalı virgül sayılmaz
    "SELECT kod /* insert into x */ FROM t -- exec sp_x",        # yorumlar sayılmaz
    "SELECT updated_at, sp_kod, exec_no FROM t",                 # sözcüğün parçası yasak değil
])
def test_tek_select_kabul(sql):
    assert ms.tek_select(sql).lower().startswith(("select", "with"))


@pytest.mark.parametrize("sql", [
    "", "DELETE FROM t", "UPDATE t SET a=1", "SELECT 1; DROP TABLE t", "DROP TABLE t", "EXEC xp_cmdshell 'dir'",
    "SELECT * INTO yeni FROM t", "select * into  #gecici from t",
    "WITH a AS (SELECT 1 AS x) DELETE FROM t", "WITH a AS (SELECT 1 AS x) UPDATE t SET a = 1",
    "SELECT * FROM OPENROWSET('SQLNCLI', 'Server=x;', 'SELECT 1')", "SELECT * FROM OPENQUERY(x, 'SELECT 1')",
    "SELECT 1 /* gizli */; DROP TABLE t", "SELECT 1\n-- yorum\n; DELETE FROM t", "SELECT 1 WAITFOR DELAY '00:00:30'",
    "SELECT 'a'' ; b' ; DROP TABLE t",
])
def test_tek_select_red(sql):
    with pytest.raises(ms.SorguHatasi):
        ms.tek_select(sql)


# --- adres ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("ip", ["169.254.169.254", "fe80::1", "224.0.0.1", "0.0.0.0", "::ffff:169.254.169.254", "240.0.0.1"])
def test_adres_reddedilir(ip):
    with pytest.raises(ms.AdresReddedildi):
        ms.guvenli_adres("x", resolve=lambda h: [ip])


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "10.1.2.3", "192.168.1.20", "8.8.8.8"])
def test_adres_kabul(ip):
    assert ms.guvenli_adres("x", resolve=lambda h: [ip]) == ip


# --- ayarlar -------------------------------------------------------------------------------------

def test_ayar_gecerli_ve_yalniz_tanimli_yontem_var():
    c = ms.create(_opts(port="14330", parola_ortam="PAROLA_X", sslmode="require"))
    assert c.port == 14330 and callable(c.stock) and c.products is None and c.dialect == "mssql"
    u = ms.create({"host": "h", "veritabani": "d", "kullanici": "u", "urun_sorgusu": "SELECT 1"})
    assert callable(u.products) and u.stock is None and u.port == 1433


@pytest.mark.parametrize("degisiklik", [
    {"host": "a b"}, {"veritabani": "x;y"}, {"kullanici": ""}, {"port": "abc"}, {"port": "0"}, {"parola_ortam": "a b"},
    {"sslmode": "prefer"}, {"sslmode": "verify-full"}, {"sslmode": "verify-ca"}, {"stok_sorgusu": "DELETE FROM t"},
])
def test_ayar_gecersiz(degisiklik):
    with pytest.raises((ms.AyarHatasi, ms.SorguHatasi)):
        ms.create(_opts(**degisiklik))


def test_parola_seceneginin_kendisi_gorunmez():
    c = ms.create(_opts(parola="gizli"))
    assert "gizli" not in repr(c) and "gizli" not in str(c.__dict__.get("password_env"))


# --- sahte sürücü --------------------------------------------------------------------------------

class _Imlec:
    def __init__(self, state):
        self._s = state
        self.description = None

    def execute(self, sql):
        self._s.executed.append(sql)
        if not sql.startswith("SET "):
            self.description = [(c,) for c in self._s.columns]
            self._rows = list(self._s.rows)

    def fetchmany(self, n):
        out, self._rows = self._rows[:n], self._rows[n:]
        return out

    def close(self):
        pass


class _Baglanti:
    def __init__(self, state):
        self._s, self.closed = state, False

    def cursor(self):
        return _Imlec(self._s)

    def close(self):
        self.closed = True


@pytest.fixture
def sahte(monkeypatch):
    state = types.SimpleNamespace(kwargs=None, conn=None, columns=["kod", "miktar"], rows=[], executed=[])

    def connect(**kwargs):
        state.kwargs = kwargs
        state.conn = _Baglanti(state)
        return state.conn

    monkeypatch.setitem(sys.modules, "pymssql", types.SimpleNamespace(connect=connect))
    monkeypatch.setattr(ms, "_cozumle", lambda host: ["127.0.0.1"])
    return state


def test_baglanti_denetlenen_ipye_kilit_ve_zaman_siniriyla(sahte, monkeypatch):
    monkeypatch.setenv("PAROLA_X", "p")
    sahte.rows = [("A", 5)]
    ms.create(_opts(host="db.ic", parola_ortam="PAROLA_X")).stock()
    k = sahte.kwargs
    assert k["server"] == "127.0.0.1" and k["password"] == "p" and k["encryption"] == "off" and k["autocommit"] is True  # yerel: şifresiz
    assert k["login_timeout"] == ms.CONNECT_TIMEOUT_SECONDS and k["timeout"] == ms.QUERY_TIMEOUT_SECONDS and k["port"] == "1433"
    assert sahte.executed[0].startswith("SET LOCK_TIMEOUT") and sahte.conn.closed


def test_uzak_adreste_sifreli_baglanti_zorunlu(sahte, monkeypatch):
    monkeypatch.setattr(ms, "_cozumle", lambda host: ["10.0.0.9"])
    with pytest.raises(ms.AyarHatasi):
        ms.create(_opts(host="db.ic", sslmode="disable")).stock()
    sahte.rows = [("A", 1)]
    ms.create(_opts(host="db.ic")).stock()
    assert sahte.kwargs["encryption"] == "require" and sahte.kwargs["server"] == "10.0.0.9"


def test_panel_parolasi_ortam_degiskenine_tercih_edilir(sahte, monkeypatch):
    monkeypatch.setenv("PAROLA_X", "ortamdan")
    sahte.rows = [("A", 1)]
    ms.create(_opts(parola="panelden", parola_ortam="PAROLA_X")).stock()
    assert sahte.kwargs["password"] == "panelden"


def test_parola_ortam_tanimsizsa_hata(sahte, monkeypatch):
    monkeypatch.delenv("YOK_PAROLA", raising=False)
    with pytest.raises(ms.AyarHatasi):
        ms.create(_opts(parola_ortam="YOK_PAROLA")).stock()


def test_ayar_komutu_hata_verirse_baglanti_kapanir(sahte, monkeypatch):
    def bozuk(self, sql):
        raise RuntimeError("x")
    monkeypatch.setattr(_Imlec, "execute", bozuk)
    with pytest.raises(RuntimeError):
        ms.create(_opts()).stock()
    assert sahte.conn.closed


def test_stok_degerleri(sahte):
    sahte.rows = [("A", Decimal("12.5")), ("B", None), ("C", -4), (" D ", 3)]
    assert ms.create(_opts()).stock() == {"A": 12.5, "B": 0.0, "C": 0.0, "D": 3.0}


def test_stok_tekrarli_kod_bozuk_miktar_ve_sutun_sayisi(sahte):
    sahte.rows = [("A", 1), ("A", 2)]
    with pytest.raises(ms.StokVerisiGecersiz):
        ms.create(_opts()).stock()
    sahte.rows = [("A", "çok")]
    with pytest.raises(ms.StokVerisiGecersiz):
        ms.create(_opts()).stock()
    sahte.columns, sahte.rows = ["kod", "a", "b"], [("A", 1, 2)]
    with pytest.raises(ms.SorguHatasi):
        ms.create(_opts()).stock()


def test_urunlerde_ondalik_tarih_ve_bayt_metne_cevrilir(sahte):
    sahte.columns, sahte.rows = ["kod", "birim_fiyat", "guncelleme", "tur"], [("A", Decimal("0.4500"), datetime.date(2026, 12, 26), b"vida")]
    c = ms.create({"host": "127.0.0.1", "veritabani": "d", "kullanici": "u", "urun_sorgusu": "SELECT 1"})
    assert list(c.products()) == [{"kod": "A", "birim_fiyat": "0.4500", "guncelleme": "2026-12-26", "tur": "vida"}]


def test_satir_siniri(sahte, monkeypatch):
    monkeypatch.setattr(ms, "MAX_ROWS", 3)
    sahte.rows = [(str(i), 1) for i in range(4)]
    with pytest.raises(ms.SatirSiniriAsildi):
        ms.create(_opts()).stock()


def test_sema_dbo_disi_sema_anahtara_yazilir(sahte):
    sahte.columns = ["table_schema", "table_name", "column_name", "data_type"]
    sahte.rows = [("dbo", "urun", "kod", "nvarchar"), ("dbo", "urun", "fiyat", "decimal"), ("muh", "urun", "kod", "int")]
    tables = ms.create({"host": "127.0.0.1", "veritabani": "d", "kullanici": "u"}).schema()
    assert [t["key"] for t in tables] == ["urun", "muh.urun"] and tables[1]["schema"] == "muh"
    assert [c["name"] for c in tables[0]["columns"]] == ["kod", "fiyat"]


def test_surucu_yoksa_anlasilir_hata(monkeypatch):
    monkeypatch.setitem(sys.modules, "pymssql", None)
    with pytest.raises(ms.SurucuYok):
        ms.create(_opts()).stock()


# --- gerçek veritabanı (isteğe bağlı) ------------------------------------------------------------

@pytest.mark.skipif(not os.environ.get("STOK_MSSQL_OKUR_PAROLA"), reason="sahte SQL Server stok veritabanı açık değil (scripts/sahte_stok_mssql)")
def test_gercek_mssql_okuma_ve_yazma_reddi():
    pymssql = pytest.importorskip("pymssql")
    base = {"host": "127.0.0.1", "port": "1434", "veritabani": "stok", "kullanici": "stok_okur", "parola_ortam": "STOK_MSSQL_OKUR_PAROLA"}
    try:
        stok = ms.create({**base, "stok_sorgusu": "SELECT kod, SUM(eldeki - rezerve) FROM dbo.depo_stok GROUP BY kod"}).stock()
    except pymssql.Error:
        pytest.skip("veritabanına ulaşılamadı")
    assert len(stok) == 9 and all(v >= 0 for v in stok.values())
