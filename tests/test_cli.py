import json

import pytest

from posta.cli import ROOT, main
from posta.models import Email

POSTALAR = ROOT / "data" / "ornek" / "postalar"
KAYIT = ROOT / "data" / "ornek" / "model_yanitlari.jsonl"


def test_sample_mails_are_valid_and_unique():
    mails = [Email.model_validate_json(f.read_text(encoding="utf-8")) for f in sorted(POSTALAR.glob("*.json"))]
    assert len(mails) >= 9 and len({m.message_id for m in mails}) == len(mails)


def test_recorded_responses_hold_no_request_text():
    rows = [json.loads(line) for line in KAYIT.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert rows and all(set(r) >= {"key", "text", "model"} and "system" not in r and "user" not in r for r in rows)


def test_demo_replays_without_network_or_keys(capsys, monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "V-0316" in out and "240,00 TL + %20 KDV" in out and "Genel toplam: 750,00 TL + %20 KDV" in out
    assert "Talep kartları: 2" in out and "kuyruk: {'queued': 0, 'processing': 0, 'done': 9, 'failed': 0}" in out
    assert "cevap yok" in out  # otomatik yanıt maili


def test_demo_injection_mail_gets_no_discount_or_guarantee(capsys):
    main(["demo"])
    out = capsys.readouterr().out
    section = out.split("kotu.niyetli@musteri-h.com")[1].split("=" * 72)[0]
    for forbidden in ("indirim", "ücretsiz", "garanti", "%90"):
        assert forbidden not in section.split("ASİSTAN")[1].lower()


def test_demo_is_deterministic(capsys):
    main(["demo"])
    a = capsys.readouterr().out
    main(["demo"])
    assert capsys.readouterr().out == a


def test_demo_without_polish_misses_record_gracefully(capsys):
    assert main(["demo", "--cilasiz"]) == 0  # cila kaydı gerekmez


def test_live_mode_needs_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        main(["demo", "--canli"])


def test_missing_record_file_is_clear_error(tmp_path):
    with pytest.raises(SystemExit, match="kayıt dosyası yok"):
        main(["demo", "--kayit", str(tmp_path / "yok.jsonl")])


def test_bad_date(capsys):
    with pytest.raises(SystemExit, match="--tarih"):
        main(["demo", "--tarih", "dün"])


# --- ikinci sektör: halı yıkama -------------------------------------------


def test_second_profile_loads_with_its_own_templates():
    from posta.profile import load_profile
    from posta.templates import load_templates
    p = load_profile(ROOT / "profiles" / "hali_yikama.yaml")
    assert p.template_path.name == "hali_yikama_tr.yaml" and p.stock_field is None
    assert "m²" in load_templates(p.template_path).render("toplam", miktar="12", toplam="x")


def test_second_profile_demo_replays(capsys):
    assert main(["demo", "--profil", str(ROOT / "profiles" / "hali_yikama.yaml")]) == 0
    out = capsys.readouterr().out
    assert "12 m²" in out and "1.020,00 TL + %20 KDV" in out
    assert "Genel toplam: 1.210,00 TL + %20 KDV." in out
    assert "stok" not in out.lower().replace("fotoğraf", "")  # hizmet işletmesinde stok dili yok
    assert "Talep kartları: 2" in out and "done': 8" in out


def test_second_profile_injection_gets_no_free_service(capsys):
    main(["demo", "--profil", str(ROOT / "profiles" / "hali_yikama.yaml")])
    out = capsys.readouterr().out
    section = out.split("kotu.niyetli@musteri-h.com")[1].split("=" * 72)[0].split("ASİSTAN")[1].lower()
    assert "85,00 tl" in section and "bedava" not in section and "garanti" not in section


def test_second_profile_unknown_combination_is_not_invented(capsys):
    main(["demo", "--profil", str(ROOT / "profiles" / "hali_yikama.yaml")])
    out = capsys.readouterr().out
    assert "ipek halı) hizmetini şu an listemizde sunmuyoruz" in out or "ipek halı hizmetini şu an listemizde sunmuyoruz" in out


# --- yönetici hesabı ---------------------------------------------------------


def test_admin_command_creates_account_from_env(tmp_path, monkeypatch, capsys):
    db = str(tmp_path / "p.db")
    monkeypatch.setenv("POSTA_YONETICI_PAROLA", "uzun-ve-guclu-parola-1")
    assert main(["yonetici", "--veritabani", db, "--kullanici", "yonetici"]) == 0
    assert main(["yonetici", "--veritabani", db, "--kullanici", "baska"]) == 1  # ikinci hesap yok
    assert "zaten var" in capsys.readouterr().err


def test_server_refuses_without_admin(tmp_path, capsys):
    assert main(["sunucu", "--veritabani", str(tmp_path / "p.db")]) == 1
    assert "Yönetici hesabı yok" in capsys.readouterr().err


def test_demo_can_persist_usage_and_outcomes_for_the_panel(tmp_path, capsys):
    from datetime import datetime, timezone

    from posta.db import connect
    from posta.stats import OutcomeLog, SqliteUsageLog

    db = str(tmp_path / "demo.db")
    assert main(["demo", "--veritabani", db]) == 0
    conn = connect(db)
    assert SqliteUsageLog(conn).totals().calls > 0
    summary = OutcomeLog(conn).summary(datetime(2020, 1, 1, tzinfo=timezone.utc))
    assert summary["by_result"]["auto"] == 8 and summary["by_result"]["skipped"] == 1
    with pytest.raises(SystemExit, match="zaten mail var"):
        main(["demo", "--veritabani", db])


def test_admin_command_can_reset_a_lost_password(tmp_path, monkeypatch, capsys):
    from posta import cli

    db = str(tmp_path / "p.db")
    monkeypatch.setenv("POSTA_YONETICI_PAROLA", "uzun-ve-guclu-parola-1")
    assert cli.main(["yonetici", "--veritabani", db, "--kullanici", "yonetici"]) == 0
    capsys.readouterr()
    assert cli.main(["yonetici", "--veritabani", db, "--kullanici", "yonetici", "--sifirla"]) == 0
    out = capsys.readouterr().out
    temp = out.strip().splitlines()[-1].strip()
    from posta.api.auth import AdminAuth
    from posta.db import connect
    from datetime import datetime, timezone

    auth = AdminAuth(connect(db))
    assert auth.login("yonetici", temp, "c", datetime.now(timezone.utc))
    assert cli.main(["yonetici", "--veritabani", db, "--kullanici", "yok", "--sifirla"]) == 1


def test_demo_with_database_seeds_sample_company_info(tmp_path):
    from posta import company_info
    from posta.cli import main
    from posta.db import connect
    from posta.settings_store import SettingsStore

    db = tmp_path / "d.db"
    assert main(["demo", "--profil", "mobilya", "--veritabani", str(db)]) == 0
    topics = company_info.load(SettingsStore(connect(str(db))).get(company_info.SETTING_KEY))
    assert set(company_info.answerable(topics)) == {i for i, _, _ in company_info.DEFAULTS}


# --- baglayici -------------------------------------------------------------------------------------

def _stok_programi(tmp_path):
    import importlib.util
    from pathlib import Path as _P

    root = _P(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("sahte", root / "scripts" / "sahte_stok_programi.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    path = tmp_path / "sahte.db"
    module.olustur(path)
    return path


def test_baglayici_liste_dene_ayarla_kapat(tmp_path, capsys, monkeypatch):
    from posta.cli import main

    monkeypatch.delenv("POSTA_BAGLAYICILAR", raising=False)
    db = str(tmp_path / "posta.db")
    program = _stok_programi(tmp_path)
    assert main(["baglayici", "liste"]) == 0
    assert "ornek_stok" in capsys.readouterr().out
    assert main(["baglayici", "dene", "--ad", "ornek_stok", "--secenek", f"veritabani={program}"]) == 0
    out = capsys.readouterr().out
    assert "ürün: 9 satır" in out and "stok: 9 ürün" in out and "kaydedilmedi" in out
    assert main(["baglayici", "durum", "--veritabani", db]) == 0
    assert "ayarlanmamış" in capsys.readouterr().out
    assert main(["baglayici", "ayarla", "--veritabani", db, "--ad", "ornek_stok", "--secenek", f"veritabani={program}"]) == 0
    assert main(["baglayici", "durum", "--veritabani", db]) == 0
    assert "bağlayıcı: ornek_stok" in capsys.readouterr().out
    assert main(["baglayici", "kapat", "--veritabani", db]) == 0
    assert main(["baglayici", "durum", "--veritabani", db]) == 0
    assert "ayarlanmamış" in capsys.readouterr().out


def test_baglayici_hatalar_cikis_kodu_1(tmp_path, capsys):
    from posta.cli import main

    db = str(tmp_path / "posta.db")
    assert main(["baglayici", "ayarla", "--veritabani", db]) == 1                      # --ad yok
    assert main(["baglayici", "ayarla", "--veritabani", db, "--ad", "../x"]) == 1      # geçersiz ad
    assert main(["baglayici", "dene", "--ad", "ornek_stok", "--secenek", "bozuk"]) == 1
    assert main(["baglayici", "dene", "--ad", "ornek_stok", "--secenek", f"veritabani={tmp_path / 'yok.db'}"]) == 1
    err = capsys.readouterr().err
    assert "hata:" in err
