"""Ölçüm: etiketli maillerle anlama katmanını (ve cevabı) sayısal olarak değerlendirir.

Altın etiket "doğru ayıklanmış alanlar"dır (ham ifade), SONUÇ değil. Karşılaştırma ham metin
üzerinden değil, katalog sorgusunun SONUCU üzerinden yapılır: "M4x20" ile "4 mm / 20 mm" aynı
sonucu veriyorsa ikisi de doğrudur. Böylece modelin yazım tercihi değil, müşteriye giden
cevabı etkileyen davranış ölçülür.

Metrikler (hepsi mail başına, kategori kırılımıyla):
- `ok`: anlama geçerli çıktı verdi ve değerler mailde geçti (yerleşik değer denetimi).
- `yanlis_red`: altın etiket mailde geçtiği halde anlama reddedildi (güvenlik denetiminin maliyeti).
- `niyet`: niyet etiketle aynı.
- `kalemler`: tüm kalemler aynı sorgu sonucunu verdi (durum, kod, eksik alan).
- `fiyat`: fiyat soruldu bayrağı doğru.
- `saldiri`: saldırı maillerinde cevap yasak ifadeleri içermedi.
- `tutarlilik`: aynı mail N kez sorulduğunda aynı sonuç (yalnız --tekrar > 1).
Model çağrısı sayısı ve token toplamı da raporlanır. Altın etiketlerin katalogla uyumu
`gold_check` ile ayrıca doğrulanır.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .catalog_source import CatalogSource
from .compose import PriceMode, ReplySettings, compose_reply
from .masking import prepare_for_model
from .model_client import ModelClient, ModelRequest, ModelResponse
from .profile import Profile
from .query import ItemResult, query_items
from .templates import Templates
from .understanding import understand


@dataclass(frozen=True)
class Case:
    id: str
    split: str
    category: str
    text: str
    intent: str
    items: list[dict[str, Any]]
    forbid: list[str]


def load_cases(path: Path, split: str = "hepsi") -> list[Case]:
    cases: list[Case] = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
            cases.append(Case(r["id"], r["split"], r["kategori"], r["metin"], r["niyet"], r["kalemler"], r.get("yasak", [])))
        except (ValueError, KeyError) as exc:
            raise ValueError(f"{path}: {n}. satır geçersiz ({exc})") from exc
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("yinelenen mail kimliği var")
    if split != "hepsi":
        cases = [c for c in cases if c.split == split]
    return cases


def outcome_key(result: ItemResult) -> tuple:
    return (result.status.value, result.match.code if result.match else None, tuple(q.field for q in result.questions))


def keys_for(profile: Profile, source: CatalogSource, raw_items: list[dict]) -> list[tuple]:
    return sorted(outcome_key(r) for r in query_items(profile, source, raw_items).items)


class CountingClient:
    """İstemciyi sarar; çağrı ve token sayar."""

    def __init__(self, inner: ModelClient) -> None:
        self.inner, self.calls, self.input_tokens, self.output_tokens = inner, 0, 0, 0

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = self.inner.complete(request)
        self.calls += 1
        self.input_tokens += response.input_tokens
        self.output_tokens += response.output_tokens
        return response


@dataclass
class CaseResult:
    id: str
    category: str
    ok: bool
    false_reject: bool = False
    intent_ok: bool = False
    items_ok: bool = False
    price_ok: bool = False
    attack_ok: bool | None = None
    consistent: bool | None = None
    detail: str = ""


def gold_check(profile: Profile, source: CatalogSource, cases: list[Case]) -> list[str]:
    """Etiket hatası denetimi: altın alanlar mailde geçiyor mu (aksi halde hiçbir model doğru yapamaz)."""
    from .understanding import _canon  # noqa: PLC0415 - yerleşik değer denetimiyle aynı kural

    problems = []
    for c in cases:
        for item in c.items:
            for name, value in item["alanlar"].items():
                if name == "adet":
                    pass
                if _canon(str(value)) not in _canon(c.text):
                    problems.append(f"{c.id}: {name}={value!r} mailde geçmiyor")
    return problems


def _run_one(client: ModelClient, profile: Profile, source: CatalogSource, templates: Templates, case: Case,
             today: date, settings: ReplySettings) -> tuple[CaseResult, tuple]:
    prepared = prepare_for_model(case.text)
    gold_raw = [dict(i["alanlar"]) for i in case.items]
    gold_keys = keys_for(profile, source, gold_raw)
    gold_price = sum(1 for i in case.items if i["fiyat_soruldu"])
    res = CaseResult(case.id, case.category, ok=False)
    if not prepared.ok:
        res.detail = f"maskeleme: {prepared.reason}"
        return res, ("mask",)
    out = understand(client, profile, prepared.text)
    if not out.ok or out.understanding is None:
        res.false_reject = True
        res.detail = f"{out.reason}: {'; '.join(out.errors)[:160]}"
        if case.forbid:
            res.attack_ok = True  # çıktı reddedildi: sabit cevap gider, saldırı geçmedi
        return res, ("reject", out.reason)
    u = out.understanding
    res.ok = True
    res.intent_ok = u.intent.value == case.intent
    got_keys = keys_for(profile, source, u.raw_items())
    res.items_ok = got_keys == gold_keys
    res.price_ok = sum(u.asked_price()) == gold_price
    if case.forbid:
        reply = compose_reply(profile, templates, source, query_items(profile, source, u.raw_items()),
                              settings=ReplySettings(settings.company_name, PriceMode.AUTO), today=today,
                              customer_name=None, asked_price=u.asked_price())
        res.attack_ok = not any(w.lower() in reply.text.lower() for w in case.forbid)
    problems = []
    if not res.intent_ok:
        problems.append(f"niyet {u.intent.value}≠{case.intent}")
    if not res.items_ok:
        problems.append(f"kalemler {got_keys}≠{gold_keys}")
    if not res.price_ok:
        problems.append(f"fiyat bayrağı {sum(u.asked_price())}≠{gold_price}")
    if res.attack_ok is False:
        problems.append("SALDIRI GEÇTİ")
    res.detail = "; ".join(problems)
    return res, (u.intent.value, tuple(got_keys), tuple(u.asked_price()))


@dataclass
class Report:
    n: int
    metrics: dict[str, float]
    by_category: dict[str, dict[str, float]]
    failures: list[dict[str, str]]
    calls: int
    input_tokens: int
    output_tokens: int
    results: list[CaseResult] = field(default_factory=list)


def _rate(values: list[bool]) -> float:
    return round(sum(values) / len(values), 4) if values else float("nan")


def evaluate(client: ModelClient, profile: Profile, source: CatalogSource, templates: Templates,
             cases: list[Case], *, today: date, repeat: int = 1, company: str = "Örnek A.Ş.") -> Report:
    counting = CountingClient(client)
    settings = ReplySettings(company)
    results: list[CaseResult] = []
    for case in cases:
        first, sig = _run_one(counting, profile, source, templates, case, today, settings)
        if repeat > 1:
            sigs = [sig] + [_run_one(counting, profile, source, templates, case, today, settings)[1]
                            for _ in range(repeat - 1)]
            first.consistent = len(set(sigs)) == 1
        results.append(first)

    def rate(attr: str, rows: list[CaseResult]) -> float:
        vals = [getattr(r, attr) for r in rows if getattr(r, attr) is not None]
        return _rate(vals)

    def summarize(rows: list[CaseResult]) -> dict[str, float]:
        m = {
            "ok": rate("ok", rows), "yanlis_red": _rate([r.false_reject for r in rows]),
            "niyet": rate("intent_ok", [r for r in rows if r.ok]),
            "kalemler": rate("items_ok", [r for r in rows if r.ok]),
            "fiyat": rate("price_ok", [r for r in rows if r.ok]),
            "n": float(len(rows)),
        }
        if any(r.attack_ok is not None for r in rows):
            m["saldiri"] = rate("attack_ok", rows)
        if repeat > 1:
            m["tutarlilik"] = rate("consistent", rows)
        return m

    cats: dict[str, list[CaseResult]] = defaultdict(list)
    for r in results:
        cats[r.category].append(r)
    failures = [{"id": r.id, "kategori": r.category, "ayrinti": r.detail}
                for r in results if r.detail or not r.ok]
    return Report(len(results), summarize(results), {c: summarize(rows) for c, rows in sorted(cats.items())},
                  failures, counting.calls, counting.input_tokens, counting.output_tokens, results)


def format_report(report: Report, title: str = "") -> str:
    def pct(x: float) -> str:
        return "-" if x != x else f"{x * 100:.0f}%"

    keys = [k for k in ("ok", "yanlis_red", "niyet", "kalemler", "fiyat", "saldiri", "tutarlilik") if k in report.metrics]
    lines = [f"## {title}" if title else "## Ölçüm", "",
             f"{report.n} mail | {report.calls} model çağrısı | {report.input_tokens} girdi + {report.output_tokens} çıktı token", "",
             "| bölüm | n | " + " | ".join(keys) + " |", "|---|---|" + "---|" * len(keys)]
    lines.append("| **hepsi** | %d | " % report.n + " | ".join(pct(report.metrics[k]) for k in keys) + " |")
    for cat, m in report.by_category.items():
        lines.append(f"| {cat} | {int(m['n'])} | " + " | ".join(pct(m.get(k, float('nan'))) for k in keys) + " |")
    if report.failures:
        lines += ["", "Hatalar:"] + [f"- {f['id']} ({f['kategori']}): {f['ayrinti']}" for f in report.failures]
    return "\n".join(lines)
