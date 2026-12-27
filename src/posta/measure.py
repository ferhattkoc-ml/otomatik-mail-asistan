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
from datetime import datetime, timedelta, timezone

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


# --- haftalık özet ------------------------------------------------------------------------------------------------------

WEEKLY_SETTING = "weekly_summary"        # "1" ise webhook'a haftalık özet gider
WEEKLY_TRIED = "weekly_summary_tried"     # son deneme zamanı (hata sonrası bekleme için)
WEEKLY_LAST = "weekly_summary_last"      # son gönderilen haftanın başlangıç günü (YYYY-MM-DD)
_INTENT = {"stok_ozellik": "stok / özellik", "fiyat": "fiyat", "adet_teklif": "adet / teklif", "genel_bilgi": "genel bilgi",
           "sikayet": "şikayet", "diger": "diğer", "-": "anlaşılmayan"}


def last_full_week(now: datetime) -> tuple[datetime, datetime]:
    """`now`dan önceki son tam hafta: pazartesi 00:00 (UTC) dahil, sonraki pazartesi hariç."""
    today = now.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    end = today - timedelta(days=today.weekday())
    return end - timedelta(days=7), end


def _delta(now_n: int, prev_n: int) -> str:
    if prev_n == 0 and now_n == 0:
        return ""
    diff = now_n - prev_n
    return f" (önceki hafta {prev_n}, {'+' if diff > 0 else ''}{diff})" if diff else f" (önceki hafta aynı: {prev_n})"


def weekly(conn: sqlite3.Connection, now: datetime) -> dict[str, object]:
    start, end = last_full_week(now)
    cur, prev = report(conn, start, end), report(conn, start - timedelta(days=7), start)
    return {"start": start.date().isoformat(), "end": (end - timedelta(days=1)).date().isoformat(), "current": cur, "previous": prev,
            "text": weekly_text(start, end, cur, prev)}


def weekly_text(start: datetime, end: datetime, cur: dict, prev: dict) -> str:
    """Düz metin özet. Yalnız sayı ve konu adı içerir (müşteri adı, adres, mail metni yok); başarı iddiası taşımaz."""
    head = f"Posta Asistan haftalık özet ({start.strftime('%d.%m')} - {(end - timedelta(days=1)).strftime('%d.%m.%Y')})"
    if cur["mails"] == 0:
        return head + "\nBu hafta işlenen mail yok."
    t, p = cur["totals"], prev["totals"]
    lines = [head,
             f"İşlenen mail: {cur['mails']}{_delta(cur['mails'], prev['mails'])}; cevap gereken: {cur['needs_reply']}, atlanan: {t['elenen']}.",
             f"Asistanın kendi cevapladığı: {t['otomatik']}{_delta(t['otomatik'], p['otomatik'])}.",
             f"Taslağa düşen: {t['taslak']}{_delta(t['taslak'], p['taslak'])}.",
             f"Size kalan: {t['insana']}{_delta(t['insana'], p['insana'])}."]
    fate = cur["fate"]
    lines.append(f"Otomatik cevaplardan {fate['auto']['sent']} tanesi gitti, {fate['auto']['cancelled']} tanesini siz iptal ettiniz; "
                 f"taslaklardan {fate['draft']['sent']} tanesi onaylanıp gitti, {fate['draft']['cancelled']} tanesi silindi, "
                 f"{fate['draft']['pending'] + fate['draft']['sending']} tanesi hâlâ onay bekliyor.")
    kept = [x for x in cur["topics"] if x["taslak"] + x["insana"] > 0][:3]
    if kept:
        lines.append("Size en çok kalan konular: " + ", ".join(f"{_INTENT.get(x['intent'], x['intent'])} ({x['taslak'] + x['insana']})" for x in kept) + ".")
    lines.append("Bunlar sayımdır; cevapların doğru olup olmadığını göstermez.")
    return "\n".join(lines)


def weekly_due(settings_get, now: datetime) -> tuple[bool, str]:
    """Bu hafta (yani az önce biten tam hafta) için özet gönderilecek mi? (gönderilecek mi, hafta başlangıcı)"""
    start = last_full_week(now)[0].date().isoformat()
    return settings_get(WEEKLY_SETTING, "") == "1" and settings_get(WEEKLY_LAST, "") != start, start
