"""Ölçüm raporu: asistan dönemde kaç maili nasıl ele aldı, gönderilen cevapların sonradan ne olduğu, insana en çok hangi konular kaldı.

Yalnız **sayım** yapar: başarı, doğruluk ya da kalite iddiası taşımaz. Bir cevabın "doğru" olup olmadığını bilmeyiz; bildiğimiz şey
cevabın giderek mi, taslak olarak mı kaldığı, insan tarafından iptal edilip edilmediği ve konunun ne olduğudur. Panelde ve haftalık
özette aynı rapor kullanılır.

Kategoriler birbirini dışlar (her mail yalnız birine girer), öncelik sırasıyla:
    elenen   ön elemede atlandı (otomatik/bülten/kendi maili...) ya da hız sınırında susuldu; cevap gerektirmeyen ya da cevaplanmayan
    insana   görüşme insana kaldı: insan devralmış (sessiz), hat çalışamadı (devir) ya da cevapla birlikte insana düştü
    taslak   cevap hazırlandı, insan onayını bekliyor (ya da bekledi)
    otomatik cevap giden kutusuna otomatik olarak yazıldı
"cevap gereken" = elenen dışındaki mailler.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from .db import epoch
from .stats import ensure_schema

MAX_TOP = 10
SKIP_PREFIX = "ön eleme"
RESULT_ELENEN = ("skipped", "rate_limited")
RESULT_INSANA = ("silent", "handed_off")
FATES = ("sent", "cancelled", "pending", "sending", "failed", "none")


def _category(result: str, handoff: int) -> str:
    if result in RESULT_ELENEN:
        return "elenen"
    if result in RESULT_INSANA or handoff:
        return "insana"
    if result == "draft":
        return "taslak"
    return "otomatik"


def report(conn: sqlite3.Connection, since: datetime, until: datetime | None = None) -> dict[str, object]:
    """[since, until) aralığındaki mailler için sayımlar. ``until`` yoksa şimdiye kadar."""
    ensure_schema(conn)
    lo = epoch(since)
    hi = epoch(until) if until is not None else 2**62
    # Her mail için en son giden kaydı alınır (alt sorgu): bir mail birden çok giden kaydı bıraksa da satır çoğalmaz.
    rows = conn.execute(
        "SELECT m.result, m.intent, m.handoff, m.reasons, o.status FROM mail_outcome m "
        "LEFT JOIN outbox o ON o.id = (SELECT MAX(id) FROM outbox WHERE mail_id = m.mail_id) "
        "WHERE m.at >= ? AND m.at < ?", (lo, hi)).fetchall()

    totals = {"otomatik": 0, "taslak": 0, "insana": 0, "elenen": 0}
    detail = {"silent": 0, "handed_off": 0, "auto_ve_insana": 0, "taslak_ve_insana": 0}
    topics: dict[str, dict[str, int]] = {}
    reasons: dict[str, int] = {}
    fate: dict[str, dict[str, int]] = {"auto": {k: 0 for k in FATES}, "draft": {k: 0 for k in FATES}}
    for result, intent, handoff, raw_reasons, status in rows:
        cat = _category(result, handoff)
        totals[cat] += 1
        if cat == "insana":
            if result == "silent":
                detail["silent"] += 1
            elif result == "handed_off":
                detail["handed_off"] += 1
            elif result == "draft":
                detail["taslak_ve_insana"] += 1
            else:
                detail["auto_ve_insana"] += 1
        if cat != "elenen":
            t = topics.setdefault(intent or "-", {"total": 0, "otomatik": 0, "taslak": 0, "insana": 0})
            t["total"] += 1
            t[cat] += 1
        if cat in ("taslak", "insana"):
            for reason in json.loads(raw_reasons):
                if not reason.startswith(SKIP_PREFIX):
                    reasons[reason] = reasons.get(reason, 0) + 1
        if result in ("auto", "draft"):
            fate[result][status if status in FATES else "none"] += 1
    needs = totals["otomatik"] + totals["taslak"] + totals["insana"]
    return {
        "mails": len(rows),
        "needs_reply": needs,
        "totals": totals,
        "insana_detail": detail,
        "topics": sorted(({"intent": k, **v} for k, v in topics.items()), key=lambda x: (-(x["taslak"] + x["insana"]), -x["total"], x["intent"]))[:MAX_TOP],
        "reasons": sorted(({"reason": k, "count": v} for k, v in reasons.items()), key=lambda x: (-x["count"], x["reason"]))[:MAX_TOP],
        "fate": fate,
    }
