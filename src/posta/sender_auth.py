"""Katman 0b: Gönderen doğrulama.

Mail sunucusunun yazdığı `Authentication-Results` başlığından SPF/DKIM/DMARC
sonuçlarını okur. Sonuç, otomatik cevabın gönderilip gönderilemeyeceğini belirler:
yalnızca VERIFIED ise otomatik gönderim serbesttir; FAILED veya UNKNOWN ise cevap
taslağa düşer ve panelde "gönderen doğrulanamadı" etiketi görünür.

Bu katman maili ELEMEZ. Sahte görünen bir mail yine işlenir, yalnızca otomatik
gönderim engellenir (ilke: emin değilsek elemiyoruz).

Güven kuralı: başlığı yazan sunucu bizim sunucumuz olmalıdır. Saldırgan kendi
mailine sahte bir `Authentication-Results: ...; dmarc=pass` satırı ekleyebilir.
Bu yüzden `trusted_servers` verilirse yalnızca o sunucu kimliğiyle başlayan
başlık dikkate alınır.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable

from .models import Email


class AuthStatus(str, Enum):
    VERIFIED = "verified"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SenderAuth:
    status: AuthStatus
    spf: str = ""
    dkim: str = ""
    dmarc: str = ""
    reasons: tuple[str, ...] = field(default_factory=tuple)

    @property
    def auto_send_allowed(self) -> bool:
        return self.status is AuthStatus.VERIFIED


@dataclass(frozen=True)
class _Result:
    method: str
    result: str
    props: dict[str, str]


_COMMENT = re.compile(r"\([^()]*\)")
_RESULT = re.compile(r"^([a-z0-9-]+)\s*=\s*([a-z]+)\b(.*)$", re.IGNORECASE | re.DOTALL)
_PROP = re.compile(r"([a-z0-9_-]+\.[a-z0-9_-]+)\s*=\s*([^\s;]+)", re.IGNORECASE)

_FAIL_RESULTS = {"fail", "softfail", "permerror", "temperror", "none", "neutral", "policy"}


def _domain(address_or_domain: str) -> str:
    value = address_or_domain.strip().strip("<>").lower()
    return value.rsplit("@", 1)[-1].rstrip(".")


def _aligned(a: str, b: str) -> bool:
    """Gevşek (relaxed) hizalama: aynı alan adı ya da biri diğerinin alt alan adı."""
    a, b = _domain(a), _domain(b)
    if not a or not b:
        return False
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def parse_authentication_results(value: str) -> tuple[str, list[_Result]]:
    """Başlığı (sunucu kimliği, sonuç listesi) olarak ayrıştırır."""
    cleaned = _COMMENT.sub("", value)
    parts = [p.strip() for p in cleaned.split(";")]
    server = parts[0].split()[0].lower() if parts and parts[0] else ""
    results: list[_Result] = []
    for part in parts[1:]:
        match = _RESULT.match(part)
        if not match:
            continue
        method, result, rest = match.groups()
        props = {k.lower(): v for k, v in _PROP.findall(rest)}
        results.append(_Result(method.lower(), result.lower(), props))
    return server, results


def verify_sender(email: Email, trusted_servers: Iterable[str] = ()) -> SenderAuth:
    """Mailin gönderen doğrulama durumunu hesaplar."""
    raw = email.header("Authentication-Results").strip()
    if not raw:
        return SenderAuth(AuthStatus.UNKNOWN, reasons=("Authentication-Results başlığı yok",))

    server, results = parse_authentication_results(raw)
    trusted = {s.strip().lower() for s in trusted_servers if s.strip()}
    if trusted and server not in trusted:
        return SenderAuth(
            AuthStatus.UNKNOWN,
            reasons=(f"başlığı yazan sunucu güvenilir listede değil: {server or '?'}",),
        )

    by_method: dict[str, list[_Result]] = {}
    for item in results:
        by_method.setdefault(item.method, []).append(item)

    def summary(method: str) -> str:
        items = by_method.get(method, [])
        if not items:
            return ""
        if any(i.result == "pass" for i in items):
            return "pass"
        return items[0].result

    spf, dkim, dmarc = summary("spf"), summary("dkim"), summary("dmarc")
    from_domain = _domain(email.sender)

    def make(status: AuthStatus, *reasons: str) -> SenderAuth:
        return SenderAuth(status, spf=spf, dkim=dkim, dmarc=dmarc, reasons=tuple(reasons))

    if dmarc == "pass":
        return make(AuthStatus.VERIFIED, "DMARC geçti")
    if dmarc in _FAIL_RESULTS - {"none"}:
        return make(AuthStatus.FAILED, f"DMARC sonucu: {dmarc}")

    # DMARC sonucu yoksa SPF/DKIM'in Gönderen alan adıyla hizalı geçmesi gerekir.
    for item in by_method.get("dkim", []):
        if item.result == "pass" and _aligned(item.props.get("header.d", ""), from_domain):
            return make(AuthStatus.VERIFIED, "DKIM geçti ve gönderen alan adıyla hizalı")
    for item in by_method.get("spf", []):
        if item.result == "pass":
            domain = item.props.get("smtp.mailfrom", "") or item.props.get("smtp.helo", "")
            if _aligned(domain, from_domain):
                return make(AuthStatus.VERIFIED, "SPF geçti ve gönderen alan adıyla hizalı")

    if spf in {"fail", "softfail"} and dkim != "pass":
        return make(AuthStatus.FAILED, f"SPF sonucu: {spf}, geçerli DKIM yok")
    if dkim == "fail" and spf != "pass":
        return make(AuthStatus.FAILED, "DKIM imzası geçersiz, geçerli SPF yok")

    return make(AuthStatus.UNKNOWN, "SPF/DKIM/DMARC sonuçlarından gönderen doğrulanamadı")
