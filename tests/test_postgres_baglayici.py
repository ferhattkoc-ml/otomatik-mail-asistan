"""connectors/postgres.py: sorgu denetimi, adres denetimi, bağlantı ayarları, okuma. Sürücü sahtelenir; gerçek veritabanı testi isteğe bağlıdır."""

from __future__ import annotations

import importlib.util
import os
import sys
import types
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("posta_connector_postgres_test", ROOT / "connectors" / "postgres.py")
pg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pg)

TEMEL = {"host": "127.0.0.1", "veritabani": "stok", "kullanici": "okur", "stok_sorgusu": "SELECT kod, miktar FROM t"}


def _opts(**extra):
    return {**TEMEL, **extra}


# --- sorgu ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("sql", ["SELECT 1", "  select kod, 1 from t;  ", "WITH a AS (SELECT 1) SELECT * FROM a"])
def test_tek_select_kabul(sql):
    assert pg.tek_select(sql).lower().startswith(("select", "with"))


@pytest.mark.parametrize("sql", ["", "   ", "DELETE FROM t", "UPDATE t SET a=1", "SELECT 1; DROP TABLE t", "DROP TABLE t", "-- x\nDELETE FROM t"])
def test_tek_select_red(sql):
    with pytest.raises(pg.SorguHatasi):
        pg.tek_select(sql)


# --- adres ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("ip", ["169.254.169.254", "fe80::1", "224.0.0.1", "0.0.0.0", "::ffff:169.254.169.254", "240.0.0.1"])
def test_adres_reddedilir(ip):
    with pytest.raises(pg.AdresReddedildi):
        pg.guvenli_adres("x", resolve=lambda h: [ip])


def test_adres_cozulen_birinden_biri_kotuyse_reddedilir():
    with pytest.raises(pg.AdresReddedildi):
        pg.guvenli_adres("x", resolve=lambda h: ["10.0.0.5", "169.254.169.254"])


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "10.1.2.3", "192.168.1.20", "8.8.8.8"])
def test_adres_kabul(ip):
    assert pg.guvenli_adres("x", resolve=lambda h: [ip]) == ip


def test_adres_cozulemezse_reddedilir():
    with pytest.raises(pg.AdresReddedildi):
        pg.guvenli_adres("x", resolve=lambda h: [])


# --- ayarlar -------------------------------------------------------------------------------------

def test_ayar_gecerli():
    c = pg.create(_opts(port="5433", parola_ortam="PAROLA_X", sslmode="require"))
    assert c.port == 5433 and callable(c.stock) and c.products is None


def test_yalniz_urun_sorgusu_olunca_stok_yontemi_yok():
    c = pg.create({"host": "h", "veritabani": "d", "kullanici": "u", "urun_sorgusu": "SELECT 1"})
    assert callable(c.products) and c.stock is None


@pytest.mark.parametrize("degisiklik", [
    {"host": "a b"}, {"host": ""}, {"veritabani": "x;y"}, {"kullanici": ""}, {"port": "abc"}, {"port": "70000"},
    {"parola_ortam": "a b"}, {"sslmode": "yok"}, {"stok_sorgusu": "DELETE FROM t"}, {"stok_sorgusu": ""},
])
def test_ayar_gecersiz(degisiklik):
    with pytest.raises((pg.AyarHatasi, pg.SorguHatasi)):
        pg.create(_opts(**degisiklik))


def test_parola_seceneginin_kendisi_gorunmez():
    c = pg.create(_opts(parola="gizli"))
    assert "gizli" not in repr(c) and "gizli" not in str(c.__dict__.get("password_env"))


# --- sahte sürücü --------------------------------------------------------------------------------

class _Imlec:
    def __init__(self, columns, rows):
        self._cols, self._rows, self.itersize = columns, list(rows), 0
        self.description = None

    def __enter__(self): return self
    def __exit__(self, *a): return False

    def execute(self, sql):
        self.sql = sql
        self.description = [types.SimpleNamespace(name=c) for c in self._cols]

    def fetchmany(self, n):
        out, self._rows = self._rows[:n], self._rows[n:]
        return out


class _Baglanti:
    def __init__(self, cursor):
        self._cursor, self.read_only, self.closed = cursor, False, False

    def cursor(self, name=None):
        self.cursor_name = name
        return self._cursor

    def close(self): self.closed = True


@pytest.fixture
def sahte(monkeypatch):
    state = types.SimpleNamespace(kwargs=None, conn=None, columns=["kod", "miktar"], rows=[])

    def connect(**kwargs):
        state.kwargs = kwargs
        state.conn = _Baglanti(_Imlec(state.columns, state.rows))
        return state.conn

    monkeypatch.setitem(sys.modules, "psycopg", types.SimpleNamespace(connect=connect))
    monkeypatch.setattr(pg, "_cozumle", lambda host: ["127.0.0.1"])
    return state


def test_baglanti_salt_okunur_ve_denetlenen_ipye(sahte, monkeypatch):
    monkeypatch.setenv("PAROLA_X", "p")
    sahte.rows = [("A", 5)]
    pg.create(_opts(parola_ortam="PAROLA_X")).stock()
    k = sahte.kwargs
    assert k["hostaddr"] == "127.0.0.1" and k["password"] == "p" and k["sslmode"] == "prefer"
    assert "default_transaction_read_only=on" in k["options"] and "statement_timeout" in k["options"]
    assert sahte.conn.read_only is True and sahte.conn.closed and sahte.conn.cursor_name


def test_uzak_adreste_ssl_zorunlu(sahte, monkeypatch):
    monkeypatch.setattr(pg, "_cozumle", lambda host: ["10.0.0.9"])
    with pytest.raises(pg.AyarHatasi):
        pg.create(_opts(host="db.ic", sslmode="prefer")).stock()
    sahte.rows = [("A", 1)]
    pg.create(_opts(host="db.ic")).stock()  # varsayılan require
    assert sahte.kwargs["sslmode"] == "require"


def test_panel_parolasi_ortam_degiskenine_tercih_edilir(sahte, monkeypatch):
    monkeypatch.setenv("PAROLA_X", "ortamdan")
    sahte.rows = [("A", 1)]
    pg.create(_opts(parola="panelden", parola_ortam="PAROLA_X")).stock()
    assert sahte.kwargs["password"] == "panelden"


def test_parola_ortam_tanimsizsa_hata(sahte, monkeypatch):
    monkeypatch.delenv("YOK_PAROLA", raising=False)
    with pytest.raises(pg.AyarHatasi):
        pg.create(_opts(parola_ortam="YOK_PAROLA")).stock()


def test_stok_degerleri(sahte):
    sahte.rows = [("A", Decimal("12.5")), ("B", None), ("C", -4), (" D ", 3)]
    assert pg.create(_opts()).stock() == {"A": 12.5, "B": 0.0, "C": 0.0, "D": 3.0}


def test_stok_tekrarli_kod_ve_bozuk_miktar(sahte):
    sahte.rows = [("A", 1), ("A", 2)]
    with pytest.raises(pg.StokVerisiGecersiz):
        pg.create(_opts()).stock()
    sahte.rows = [("A", "çok")]
    with pytest.raises(pg.StokVerisiGecersiz):
        pg.create(_opts()).stock()


def test_stok_iki_sutun_olmali(sahte):
    sahte.columns, sahte.rows = ["kod", "a", "b"], [("A", 1, 2)]
    with pytest.raises(pg.SorguHatasi):
        pg.create(_opts()).stock()


def test_urunlerde_ondalik_ve_tarih_metne_cevrilir(sahte):
    import datetime
    sahte.columns, sahte.rows = ["kod", "birim_fiyat", "guncelleme"], [("A", Decimal("0.450"), datetime.date(2026, 12, 26))]
    c = pg.create({"host": "127.0.0.1", "veritabani": "d", "kullanici": "u", "urun_sorgusu": "SELECT 1"})
    assert list(c.products()) == [{"kod": "A", "birim_fiyat": "0.450", "guncelleme": "2026-12-26"}]


def test_satir_siniri(sahte, monkeypatch):
    monkeypatch.setattr(pg, "MAX_ROWS", 3)
    sahte.rows = [(str(i), 1) for i in range(4)]
    with pytest.raises(pg.SatirSiniriAsildi):
        pg.create(_opts()).stock()


def test_surucu_yoksa_anlasilir_hata(monkeypatch):
    monkeypatch.setitem(sys.modules, "psycopg", None)  # içe aktarma ImportError verir
    with pytest.raises(pg.SurucuYok):
        pg.create(_opts()).stock()


# --- gerçek veritabanı (isteğe bağlı) ------------------------------------------------------------

@pytest.mark.skipif(not os.environ.get("STOK_DB_OKUR_PAROLA"), reason="sahte PostgreSQL stok veritabanı açık değil (scripts/sahte_stok_postgres)")
def test_gercek_postgres_okuma_ve_yazma_reddi():
    psycopg = pytest.importorskip("psycopg")
    base = {"host": "127.0.0.1", "port": "5433", "veritabani": "stok", "kullanici": "stok_okur", "parola_ortam": "STOK_DB_OKUR_PAROLA"}
    try:
        stok = pg.create({**base, "stok_sorgusu": "SELECT kod, SUM(eldeki - rezerve) FROM depo_stok GROUP BY kod"}).stock()
    except psycopg.OperationalError:
        pytest.skip("veritabanına ulaşılamadı")
    assert len(stok) == 9 and all(v >= 0 for v in stok.values())
    with pytest.raises(Exception) as err:  # salt okunur işlem yazmayı reddeder
        pg.create({**base, "stok_sorgusu": "WITH x AS (UPDATE urun SET fiyat=0 RETURNING kod) SELECT kod, 1 FROM x"}).stock()
    assert type(err.value).__name__ == "FeatureNotSupported"
