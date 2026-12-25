from posta.models import Email
from posta.sender_auth import AuthStatus, parse_authentication_results, verify_sender


def mail(auth: str | None, sender: str = "ali@musteri.com") -> Email:
    headers = {} if auth is None else {"Authentication-Results": auth}
    return Email(message_id="<1@x>", sender=sender, subject="Fiyat", headers=headers)


def status(auth, sender="ali@musteri.com", **kw):
    return verify_sender(mail(auth, sender), **kw).status


# --- ayrıştırma ---------------------------------------------------------


def test_parse_basic():
    server, res = parse_authentication_results(
        "mx.firma.com; spf=pass smtp.mailfrom=musteri.com; dkim=pass header.d=musteri.com"
    )
    assert server == "mx.firma.com"
    assert [(r.method, r.result) for r in res] == [("spf", "pass"), ("dkim", "pass")]
    assert res[1].props["header.d"] == "musteri.com"


def test_parse_ignores_comments():
    _, res = parse_authentication_results(
        "mx.firma.com; dmarc=fail (p=reject dmarc=pass) header.from=musteri.com"
    )
    assert res[0].method == "dmarc" and res[0].result == "fail"


def test_parse_garbage_does_not_crash():
    assert parse_authentication_results("")[1] == []
    assert parse_authentication_results(";;;===;")[1] == []


# --- doğrulanmış --------------------------------------------------------


def test_dmarc_pass_verified():
    assert status("mx.firma.com; dmarc=pass header.from=musteri.com") is AuthStatus.VERIFIED


def test_aligned_dkim_without_dmarc_verified():
    assert status("mx.firma.com; dkim=pass header.d=musteri.com") is AuthStatus.VERIFIED


def test_aligned_spf_without_dmarc_verified():
    assert status("mx.firma.com; spf=pass smtp.mailfrom=bounce.musteri.com") is AuthStatus.VERIFIED


def test_one_of_several_dkim_signatures_passes():
    auth = "mx.firma.com; dkim=fail header.d=baska.com; dkim=pass header.d=musteri.com"
    assert status(auth) is AuthStatus.VERIFIED


# --- benzer görünen ama doğrulanmamış -----------------------------------


def test_dkim_pass_for_other_domain_is_not_verification():
    # Saldırgan kendi alan adıyla imzalamış, Gönderen alanı ise müşteri gibi görünüyor.
    assert status("mx.firma.com; dkim=pass header.d=saldirgan.net") is AuthStatus.UNKNOWN


def test_spf_pass_for_other_domain_is_not_verification():
    assert status("mx.firma.com; spf=pass smtp.mailfrom=saldirgan.net") is AuthStatus.UNKNOWN


def test_lookalike_suffix_is_not_aligned():
    # "evilmusteri.com", "musteri.com" alt alan adı değildir.
    assert status("mx.firma.com; dkim=pass header.d=evilmusteri.com") is AuthStatus.UNKNOWN


def test_dmarc_fail_overrides_other_passes():
    auth = "mx.firma.com; spf=pass smtp.mailfrom=musteri.com; dmarc=fail header.from=musteri.com"
    assert status(auth) is AuthStatus.FAILED


def test_spf_softfail_without_dkim_failed():
    assert status("mx.firma.com; spf=softfail smtp.mailfrom=musteri.com") is AuthStatus.FAILED


def test_dkim_fail_without_spf_failed():
    assert status("mx.firma.com; dkim=fail header.d=musteri.com") is AuthStatus.FAILED


def test_spf_fail_but_aligned_dkim_pass_is_verified():
    auth = "mx.firma.com; spf=fail smtp.mailfrom=liste.com; dkim=pass header.d=musteri.com"
    assert status(auth) is AuthStatus.VERIFIED


def test_dmarc_none_is_not_failure_but_not_verified():
    assert status("mx.firma.com; dmarc=none header.from=musteri.com") is AuthStatus.UNKNOWN


# --- başlık yok / güvenilmeyen sunucu -----------------------------------


def test_missing_header_unknown():
    result = verify_sender(mail(None))
    assert result.status is AuthStatus.UNKNOWN
    assert not result.auto_send_allowed


def test_forged_header_from_untrusted_server_ignored():
    auth = "saldirgan.net; dmarc=pass header.from=musteri.com"
    assert status(auth, trusted_servers=["mx.firma.com"]) is AuthStatus.UNKNOWN


def test_trusted_server_matches_case_insensitively():
    auth = "MX.Firma.com; dmarc=pass header.from=musteri.com"
    assert status(auth, trusted_servers=["mx.firma.com"]) is AuthStatus.VERIFIED


def test_header_name_case_insensitive():
    e = Email(
        message_id="<1@x>",
        sender="ali@musteri.com",
        headers={"authentication-results": "mx.firma.com; dmarc=pass"},
    )
    assert verify_sender(e).status is AuthStatus.VERIFIED


def test_only_verified_allows_auto_send():
    assert verify_sender(mail("mx.firma.com; dmarc=pass")).auto_send_allowed
    assert not verify_sender(mail("mx.firma.com; dmarc=fail")).auto_send_allowed
    assert not verify_sender(mail(None)).auto_send_allowed
