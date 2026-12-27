"""Hazır program şablonları: biçim denetimi, şemaya uygulama, depodaki şablonların sahte veritabanı şemasıyla uyumu ve API ucu."""

import re
from pathlib import Path

import pytest
import yaml

from posta.program_template import TemplateError, apply_template, get_template, list_templates, load_template, parse_template

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "program_sablonlari"
CATALOG = ["kod", "tur", "malzeme", "birim_fiyat", "cap_mm", "boy_mm"]


def _raw(**over):
    raw = {"id": "deneme", "ad": "Deneme", "veritabani": "postgres", "durum": "dogrulanmadi", "dogrulama": "belgeden",
           "urunler": {"tablo": "STOKLAR", "sutunlar": {"kod": "STOK_KODU", "tur": "GRUP"}},
           "stok": {"tablo": "BAKIYE", "kod": "STOK_KODU", "miktar": "MIKTAR", "rezerve": "REZERVE"}}
    raw.update(over)
    return raw


def _tables():
    return [
        {"key": "stoklar", "schema": "public", "table": "stoklar", "columns": [{"name": "stok_kodu", "type": "text"}, {"name": "grup", "type": "text"}]},
        {"key": "bakiye", "schema": "public", "table": "bakiye", "columns": [{"name": c, "type": "numeric"} for c in ("stok_kodu", "miktar", "rezerve")]},
    ]


def test_gecerli_sablon_okunur():
    t = parse_template(_raw(), "deneme")
    assert t.status == "dogrulanmadi" and t.products["columns"]["kod"] == "STOK_KODU" and t.stock["rezerve"] == "REZERVE"
    assert t.public()["verification"] == "belgeden" and "products" not in t.public()


@pytest.mark.parametrize("over, hint", [
    ({"id": "baska"}, "dosya adıyla"),
    ({"veritabani": "oracle"}, "veritabani"),
    ({"durum": "belki"}, "durum"),
    ({"dogrulama": ""}, "dogrulama"),
    ({"urunler": {"tablo": "x", "sutunlar": {"tur": "a"}}}, "kod"),
    ({"urunler": None, "stok": None}, "en az biri"),
    ({"bilinmeyen": 1}, "bilinmeyen alan"),
    ({"stok": {"tablo": "b", "kod": "a"}}, "stok.miktar"),
    ({"stok": {"tablo": "b", "kod": "a", "miktar": "m", "sorgu": "DROP TABLE x"}}, "bilinmeyen alan"),
    ({"urunler": {"tablo": "x", "sutunlar": {"kod": 5}}}, "geçersiz"),
])
def test_gecersiz_sablon_reddedilir(over, hint):
    with pytest.raises(TemplateError) as exc:
        parse_template(_raw(**over), "deneme")
    assert hint in str(exc.value)


def test_buyuk_kucuk_harf_farki_onemsiz_ve_gercek_yazilis_kullanilir():
    out = apply_template(parse_template(_raw(), "deneme"), _tables(), CATALOG)
    assert out["missing"] == []
    assert out["suggest"]["products"] == {"table": "stoklar", "columns": {"kod": {"column": "stok_kodu"}, "tur": {"column": "grup"}}}
    assert out["suggest"]["stock"] == {"table": "bakiye", "code": "stok_kodu", "quantity": "miktar", "reserved": "rezerve"}


def test_eksik_tablo_ve_sutun_bildirilir_sessizce_yutulmaz():
    tables = _tables()
    tables[0]["columns"] = [{"name": "stok_kodu", "type": "text"}]            # 'grup' yok
    tables[1]["columns"] = [{"name": "stok_kodu", "type": "text"}]            # miktar ve rezerve yok
    out = apply_template(parse_template(_raw(), "deneme"), tables, CATALOG)
    assert out["suggest"]["products"]["columns"] == {"kod": {"column": "stok_kodu"}}
    assert out["suggest"]["stock"] is None
    assert any("'GRUP'" in m for m in out["missing"]) and any("miktar" in m for m in out["missing"]) and any("rezerve" in m for m in out["missing"])
    gone = apply_template(parse_template(_raw(), "deneme"), [], CATALOG)
    assert gone["suggest"] == {"products": None, "stock": None} and len(gone["missing"]) == 2


def test_koddan_yoksun_urun_eslemesi_onerilmez():
    tables = _tables()
    tables[0]["columns"] = [{"name": "grup", "type": "text"}]
    out = apply_template(parse_template(_raw(), "deneme"), tables, CATALOG)
    assert out["suggest"]["products"] is None and any("ürün kodu" in m for m in out["missing"])


def test_firmada_olmayan_katalog_sutunu_atlanir_ve_bildirilir():
    out = apply_template(parse_template(_raw(), "deneme"), _tables(), ["kod"])
    assert out["suggest"]["products"]["columns"] == {"kod": {"column": "stok_kodu"}}
    assert any(m.startswith("tur:") for m in out["missing"])


def test_sema_verilirse_yalniz_o_semadaki_tablo_secilir():
    tables = _tables()
    tables.append({"key": "ik.stoklar", "schema": "ik", "table": "stoklar", "columns": [{"name": "stok_kodu", "type": "text"}]})
    raw = _raw(urunler={"tablo": "stoklar", "sema": "ik", "sutunlar": {"kod": "stok_kodu"}})
    assert apply_template(parse_template(raw, "deneme"), tables, CATALOG)["suggest"]["products"]["table"] == "ik.stoklar"


def test_klasor_listesi_bozuk_dosyayi_atlar_ve_ceker_yolunu_kapatir(tmp_path):
    (tmp_path / "iyi.yaml").write_text(yaml.safe_dump(_raw(id="iyi")), encoding="utf-8")
    (tmp_path / "bozuk.yaml").write_text("id: [", encoding="utf-8")
    (tmp_path / "yanlis_ad.yaml").write_text(yaml.safe_dump(_raw(id="baska")), encoding="utf-8")
    assert [t.id for t in list_templates(tmp_path)] == ["iyi"]
    assert list_templates(tmp_path, "mysql") == [] and list_templates(tmp_path / "yok") == []
    for bad in ("../iyi", "iyi/../iyi", "IYI", "", "iyi.yaml"):
        with pytest.raises(TemplateError):
            get_template(tmp_path, bad)


def _create_tables(sql_path: Path) -> list[dict]:
    """Sahte veritabanının CREATE TABLE ifadelerinden şema çıkarır: şablonlar uydurma ad içermesin."""
    tables = []
    for schema, name, body in re.findall(r"CREATE TABLE (?:(dbo)\.)?(\w+) \((.*?)\n\)[^;]*;", sql_path.read_text(encoding="utf-8"), re.S):
        cols = [m.group(1) for line in body.split("\n") for m in [re.match(r"\s*(\w+)\s+(?:TEXT|NUMERIC|BOOLEAN|VARCHAR|NVARCHAR|DECIMAL|BIT|INTEGER|INT)", line)] if m]
        cols += re.findall(r",\s+(\w+)\s+(?:TEXT|NUMERIC|BOOLEAN|VARCHAR|NVARCHAR|DECIMAL|BIT|INTEGER|INT)", body)
        tables.append({"key": name, "schema": schema or "public", "table": name, "columns": [{"name": c, "type": "x"} for c in dict.fromkeys(cols)]})
    return tables


@pytest.mark.parametrize("file, sql", [("ornek_depo.yaml", "sahte_stok_postgres"), ("ornek_depo_mysql.yaml", "sahte_stok_mysql"), ("ornek_depo_mssql.yaml", "sahte_stok_mssql")])
def test_depodaki_ornek_sablonlar_sahte_veritabaniyla_uyumlu(file, sql):
    tables = _create_tables(ROOT / "scripts" / sql / "init" / "01-veri.sql")
    assert {"urun", "depo_stok", "erp_kart", "erp_fiyat", "erp_bakiye"} <= {t["table"] for t in tables}
    template = load_template(DIR / file)
    out = apply_template(template, tables, CATALOG)
    assert out["missing"] == [] and out["suggest"]["products"] and out["suggest"]["stock"]
    assert set(out["suggest"]["products"]["columns"]) == {"kod", "tur", "cap_mm", "boy_mm", "malzeme", "birim_fiyat"}


def test_depodaki_tum_sablonlar_gecerli_ve_durumu_durust():
    files = sorted(DIR.glob("*.yaml"))
    assert files and len(list_templates(DIR)) == len(files)  # biri bozulursa sessizce kaybolmasın
    for path in files:
        t = load_template(path)
        assert t.verification, path.name


# --- birleştirmeli şablonlar ---------------------------------------------------------------------

def _joined_raw(**over):
    raw = _raw(
        urunler={"tablo": "kart", "birlestir": [{"ad": "fiyat", "tablo": "fiyat", "ana": "id", "onun": "kart_id"}],
                 "sutunlar": {"kod": "kod", "tur": "grup", "birim_fiyat": "fiyat.tutar"}},
        stok={"tablo": "bakiye", "birlestir": [{"ad": "kart", "tablo": "kart", "ana": "kart_id", "onun": "id", "ic": True}], "kod": "kart.kod", "miktar": "mevcut", "rezerve": "rezerve"},
    )
    raw.update(over)
    return raw


def _joined_tables():
    def table(name, *cols):
        return {"key": name, "schema": "public", "table": name, "columns": [{"name": c, "type": "x"} for c in cols]}
    return [table("kart", "id", "kod", "grup"), table("fiyat", "kart_id", "tutar"), table("bakiye", "kart_id", "mevcut", "rezerve")]


def test_birlestirmeli_sablon_hazir_sorgu_uretir():
    out = apply_template(parse_template(_joined_raw(), "deneme"), _joined_tables(), CATALOG)
    assert out["missing"] == [] and out["suggest"] == {"products": None, "stock": None}
    assert out["queries"]["urun_sorgusu"] == ('SELECT t0."kod" AS "kod", t0."grup" AS "tur", j1."tutar" AS "birim_fiyat" FROM "public"."kart" AS t0 '
                                             'LEFT JOIN "public"."fiyat" AS j1 ON t0."id" = j1."kart_id" ORDER BY t0."kod"')
    assert out["queries"]["stok_sorgusu"].startswith('SELECT j1."kod", SUM(COALESCE(t0."mevcut", 0) - COALESCE(t0."rezerve", 0)) FROM "public"."bakiye" AS t0 INNER JOIN')


def test_birlestirmeli_sablonda_eksikler_bildirilir_ve_sorgu_kurulmaz():
    tables = [t for t in _joined_tables() if t["table"] != "fiyat"]
    out = apply_template(parse_template(_joined_raw(), "deneme"), tables, CATALOG)
    assert "urun_sorgusu" not in out["queries"] and "stok_sorgusu" in out["queries"]
    assert any("birleştirilen tablo: fiyat" in m for m in out["missing"])
    tables = _joined_tables()
    tables[2]["columns"] = [{"name": "kart_id", "type": "x"}]
    out = apply_template(parse_template(_joined_raw(), "deneme"), tables, CATALOG)
    assert "stok_sorgusu" not in out["queries"] and any("stok miktarı" in m for m in out["missing"])


@pytest.mark.parametrize("over, hint", [
    ({"urunler": {"tablo": "k", "sutunlar": {"kod": "yok.kod"}}}, "tanımsız bir birleştirmeye"),
    ({"urunler": {"tablo": "k", "birlestir": [{"ad": "Buyuk", "tablo": "f", "ana": "a", "onun": "b"}], "sutunlar": {"kod": "kod"}}}, "birlestir.ad"),
    ({"urunler": {"tablo": "k", "birlestir": [{"ad": "f", "tablo": "f", "ana": "a"}], "sutunlar": {"kod": "kod"}}}, "birlestir.onun"),
    ({"urunler": {"tablo": "k", "birlestir": [{"ad": "f", "tablo": "f", "ana": "a", "onun": "b", "sorgu": "x"}], "sutunlar": {"kod": "kod"}}}, "bilinmeyen alan"),
    ({"urunler": {"tablo": "k", "birlestir": [{"ad": f"f{i}", "tablo": "f", "ana": "a", "onun": "b"} for i in range(4)], "sutunlar": {"kod": "kod"}}}, "en çok 3"),
    ({"urunler": {"tablo": "k", "birlestir": [{"ad": "f", "tablo": "f", "ana": "a", "onun": "b"}] * 2, "sutunlar": {"kod": "kod"}}}, "tekrarlanmamalı"),
])
def test_birlestirmeli_sablon_gecersiz_tanimlar_reddedilir(over, hint):
    with pytest.raises(TemplateError) as exc:
        parse_template(_raw(**over), "deneme")
    assert hint in str(exc.value)


@pytest.mark.parametrize("file, sql", [("ornek_erp.yaml", "sahte_stok_postgres"), ("ornek_erp_mysql.yaml", "sahte_stok_mysql"), ("ornek_erp_mssql.yaml", "sahte_stok_mssql")])
def test_depodaki_birlestirmeli_sablonlar_sahte_veritabaniyla_uyumlu(file, sql):
    tables = _create_tables(ROOT / "scripts" / sql / "init" / "01-veri.sql")
    out = apply_template(load_template(DIR / file), tables, CATALOG)
    assert out["missing"] == [] and set(out["queries"]) == {"urun_sorgusu", "stok_sorgusu"}
    assert " JOIN " in out["queries"]["urun_sorgusu"] and "GROUP BY" in out["queries"]["stok_sorgusu"]
