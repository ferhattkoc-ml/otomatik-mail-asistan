"""Sütun eşleme sihirbazı: tahmin ve sorgu üretimi. Adlar gerçek şemaya karşı doğrulanır, tırnaklanır; enjeksiyon geçmez."""

import pytest

from posta.sql_mapping import (MappingError, build_products, build_stock, guess_products, guess_stock, normalize,
                               quote_identifier, quote_literal)

CATALOG = ["kod", "tur", "cap_mm", "boy_mm", "malzeme", "stok", "birim_fiyat", "para_birimi", "kdv_durumu", "kdv_orani", "guncelleme"]
TABLES = [
    {"key": "urun", "schema": "public", "table": "urun", "columns": [
        {"name": n, "type": "text"} for n in ("Stok Kodu", "Türü", "Çap", "Boy", "malzeme", "Fiyat", "aktif")]},
    {"key": "depo_stok", "schema": "public", "table": "depo_stok", "columns": [
        {"name": n, "type": "numeric"} for n in ("kod", "depo", "eldeki", "rezerve")]},
    {"key": "log", "schema": "public", "table": "log", "columns": [{"name": "id", "type": "int"}]},
    {"key": "ozel.tablo", "schema": "ozel", "table": "tablo", "columns": [{"name": "kod", "type": "text"}, {"name": "x", "type": "text"}]},
]


def test_normalize_turkce_ve_isaretler():
    assert normalize("Stok Kodu") == "stokkodu" and normalize("Çap (mm)") == "capmm" and normalize("ÜRÜN_KODU") == "urunkodu"


def test_urun_tahmini_adlardan_yapilir():
    g = guess_products(CATALOG, TABLES)
    assert g["table"] == "urun"
    m = g["columns"]
    assert m["kod"] == {"column": "Stok Kodu"} and m["tur"] == {"column": "Türü"}
    assert m["birim_fiyat"] == {"column": "Fiyat"} and m["cap_mm"] == {"column": "Çap"} and m["boy_mm"] == {"column": "Boy"}
    assert "para_birimi" not in m  # kaynakta yok: kullanıcı sabit değer verir


def test_urun_tahmini_yeterli_eslesme_yoksa_bos():
    assert guess_products(CATALOG, [TABLES[2]]) is None


def test_stok_tahmini():
    assert guess_stock(TABLES) == {"table": "depo_stok", "code": "kod", "quantity": "eldeki", "reserved": "rezerve", "sellable": False}
    assert guess_stock([TABLES[2]]) is None


def test_satilabilir_stok_sutunu_varsa_tercih_edilir_ve_rezerve_dusulmez():
    t = [{"key": "stok", "schema": "public", "table": "stok", "columns": [{"name": n, "type": "x"} for n in ("Stok Kodu", "Eldeki", "Rezerve", "Satılabilir Stok")]}]
    assert guess_stock(t) == {"table": "stok", "code": "Stok Kodu", "quantity": "Satılabilir Stok", "reserved": None, "sellable": True}


def test_tirnaklama():
    assert quote_identifier("postgres", 'a"b') == '"a""b"' and quote_identifier("mysql", "a`b") == "`a``b`"
    assert quote_literal("postgres", "O'Neil") == "'O''Neil'" and quote_literal("mysql", "a\\b'c") == "'a\\\\b''c'"
    with pytest.raises(MappingError):
        quote_literal("postgres", "x" * 51)
    with pytest.raises(MappingError):
        quote_literal("postgres", "a\nb")


def test_urun_sorgusu_uretimi():
    sql = build_products("postgres", CATALOG, TABLES, {"table": "urun", "columns": {
        "birim_fiyat": {"column": "Fiyat"}, "kod": {"column": "Stok Kodu"}, "para_birimi": {"value": "TL"}}})
    assert sql == ('SELECT "Stok Kodu" AS "kod", "Fiyat" AS "birim_fiyat", \'TL\' AS "para_birimi" FROM "public"."urun" ORDER BY "Stok Kodu"')


def test_mysql_urun_sorgusu_tablo_semasiz_geri_tirnak():
    t = [{"key": "urun", "schema": None, "table": "urun", "columns": [{"name": "kod", "type": "t"}]}]
    assert build_products("mysql", CATALOG, t, {"table": "urun", "columns": {"kod": {"column": "kod"}}}) == "SELECT `kod` AS `kod` FROM `urun` ORDER BY `kod`"


def test_baska_semadaki_tablo_nitelikli_gelir():
    sql = build_products("postgres", CATALOG, TABLES, {"table": "ozel.tablo", "columns": {"kod": {"column": "kod"}}})
    assert 'FROM "ozel"."tablo"' in sql


@pytest.mark.parametrize("mapping", [
    {"table": "yok", "columns": {"kod": {"column": "kod"}}},
    {"table": "urun", "columns": {}},
    {"table": "urun", "columns": {"kod": {"column": "yok_sutun"}}},
    {"table": "urun", "columns": {"kod": {"column": "Stok Kodu"}, "uydurma": {"column": "Boy"}}},
    {"table": "urun", "columns": {"tur": {"column": "Türü"}}},                     # ürün kodu eşlenmemiş
    {"table": "urun", "columns": {"kod": {"value": "A"}}},                          # ürün kodu sabit olamaz
    {"table": "urun", "columns": {"kod": {"column": "Stok Kodu"}, "tur": "x"}},
    {"table": "urun", "columns": {"kod": {"column": 'Stok Kodu"; DROP TABLE urun; --'}}},
    {"table": 'urun"; DROP TABLE urun; --', "columns": {"kod": {"column": "Stok Kodu"}}},
])
def test_urun_eslemesi_gecersiz(mapping):
    with pytest.raises(MappingError):
        build_products("postgres", CATALOG, TABLES, mapping)


def test_sabit_degerde_tirnak_kacar_noktali_virgul_reddedilir():
    sql = build_products("postgres", CATALOG, TABLES, {"table": "urun", "columns": {
        "kod": {"column": "Stok Kodu"}, "para_birimi": {"value": "O'Neil"}}})
    assert "'O''Neil' AS \"para_birimi\"" in sql
    with pytest.raises(MappingError):
        build_products("postgres", CATALOG, TABLES, {"table": "urun", "columns": {
            "kod": {"column": "Stok Kodu"}, "para_birimi": {"value": "TL'; DROP TABLE urun; --"}}})


def test_stok_sorgusu_uretimi():
    m = {"table": "depo_stok", "code": "kod", "quantity": "eldeki", "reserved": "rezerve"}
    assert build_stock("postgres", TABLES, m) == 'SELECT "kod", SUM(COALESCE("eldeki", 0) - COALESCE("rezerve", 0)) FROM "public"."depo_stok" GROUP BY "kod"'
    assert build_stock("mysql", [dict(TABLES[1], schema=None)], dict(m, reserved=None)) == "SELECT `kod`, SUM(COALESCE(`eldeki`, 0)) FROM `depo_stok` GROUP BY `kod`"


@pytest.mark.parametrize("mapping", [
    {"table": "depo_stok", "code": "kod"}, {"table": "depo_stok", "quantity": "eldeki"},
    {"table": "depo_stok", "code": "yok", "quantity": "eldeki"}, {"table": "depo_stok", "code": "kod", "quantity": "eldeki", "reserved": "yok"},
    {"table": "yok", "code": "kod", "quantity": "eldeki"},
])
def test_stok_eslemesi_gecersiz(mapping):
    with pytest.raises(MappingError):
        build_stock("postgres", TABLES, mapping)


def test_mssql_koseli_parantez_ve_unicode_sabit():
    assert quote_identifier("mssql", "Stok]Kodu") == "[Stok]]Kodu]" and quote_literal("mssql", "O'Neil çelik") == "N'O''Neil çelik'"
    assert quote_literal("mssql", "a\\b") == "N'a\\b'"  # ters eğik çizgi SQL Server'da özel değil
    t = [{"key": "urun", "schema": "dbo", "table": "urun", "columns": [{"name": "Stok Kodu", "type": "nvarchar"}, {"name": "Fiyat", "type": "decimal"}]}]
    sql = build_products("mssql", CATALOG, t, {"table": "urun", "columns": {"kod": {"column": "Stok Kodu"}, "birim_fiyat": {"column": "Fiyat"}, "para_birimi": {"value": "TL"}}})
    assert sql == "SELECT [Stok Kodu] AS [kod], [Fiyat] AS [birim_fiyat], N'TL' AS [para_birimi] FROM [dbo].[urun] ORDER BY [Stok Kodu]"


def test_mssql_stok_sorgusu_ve_enjeksiyon_reddi():
    t = [{"key": "depo_stok", "schema": "dbo", "table": "depo_stok", "columns": [{"name": n, "type": "x"} for n in ("kod", "eldeki", "rezerve")]}]
    m = {"table": "depo_stok", "code": "kod", "quantity": "eldeki", "reserved": "rezerve"}
    assert build_stock("mssql", t, m) == "SELECT [kod], SUM(COALESCE([eldeki], 0) - COALESCE([rezerve], 0)) FROM [dbo].[depo_stok] GROUP BY [kod]"
    with pytest.raises(MappingError):
        build_stock("mssql", t, dict(m, code="kod]; DROP TABLE x;--"))


# --- birleştirmeli sorgular ----------------------------------------------------------------------

JT = [
    {"key": "kart", "schema": "dbo", "table": "kart", "columns": [{"name": n, "type": "x"} for n in ("id", "kod", "ad")]},
    {"key": "bakiye", "schema": "dbo", "table": "bakiye", "columns": [{"name": n, "type": "x"} for n in ("kart_id", "mevcut", "rezerve")]},
    {"key": "fiyat", "schema": "dbo", "table": "fiyat", "columns": [{"name": n, "type": "x"} for n in ("kart_id", "tutar")]},
]


def test_birlestirmeli_urun_sorgusu():
    from posta.sql_mapping import build_products_joined
    m = {"table": "kart", "joins": [{"name": "fiyat", "table": "fiyat", "main": "id", "other": "kart_id"}],
         "columns": {"kod": {"column": "kod"}, "tur": {"column": "ad"}, "birim_fiyat": {"column": "tutar", "join": "fiyat"}}}
    assert build_products_joined("mssql", CATALOG, JT, m) == (
        "SELECT t0.[kod] AS [kod], t0.[ad] AS [tur], j1.[tutar] AS [birim_fiyat] FROM [dbo].[kart] AS t0 "
        "LEFT JOIN [dbo].[fiyat] AS j1 ON t0.[id] = j1.[kart_id] ORDER BY t0.[kod]")
    assert build_products_joined("postgres", CATALOG, JT, m).startswith('SELECT t0."kod" AS "kod"')


def test_birlestirmeli_stok_sorgusu_kodu_baska_tablodan_alir():
    from posta.sql_mapping import build_stock_joined
    m = {"table": "bakiye", "joins": [{"name": "kart", "table": "kart", "main": "kart_id", "other": "id", "inner": True}],
         "code": {"column": "kod", "join": "kart"}, "quantity": {"column": "mevcut"}, "reserved": {"column": "rezerve"}}
    assert build_stock_joined("mysql", JT, m) == (
        "SELECT j1.`kod`, SUM(COALESCE(t0.`mevcut`, 0) - COALESCE(t0.`rezerve`, 0)) FROM `dbo`.`bakiye` AS t0 "
        "INNER JOIN `dbo`.`kart` AS j1 ON t0.`kart_id` = j1.`id` GROUP BY j1.`kod`")


@pytest.mark.parametrize("change", [
    {"joins": [{"name": "Fiyat", "table": "fiyat", "main": "id", "other": "kart_id"}]},                       # ad biçimi
    {"joins": [{"name": "f", "table": "yok", "main": "id", "other": "kart_id"}]},                             # tablo yok
    {"joins": [{"name": "f", "table": "fiyat", "main": "id", "other": "x]; DROP TABLE y;--"}]},            # sütun yok (enjeksiyon)
    {"joins": [{"name": "f", "table": "fiyat", "main": "id", "other": "kart_id"}] * 2},                      # tekrarlı ad
    {"joins": [{"name": f"f{i}", "table": "fiyat", "main": "id", "other": "kart_id"} for i in range(4)]},    # çok birleştirme
    {"columns": {"kod": {"column": "tutar", "join": "olmayan"}}},                                             # bilinmeyen birleştirme
    {"columns": {"kod": {"column": "yok_sutun"}}},
])
def test_birlestirmeli_urun_gecersiz_tanimlar_reddedilir(change):
    from posta.sql_mapping import build_products_joined
    m = {"table": "kart", "joins": [], "columns": {"kod": {"column": "kod"}}, **change}
    with pytest.raises(MappingError):
        build_products_joined("postgres", CATALOG, JT, m)
