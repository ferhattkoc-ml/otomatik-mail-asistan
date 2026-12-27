"""Devredilenlerden öğrenme: size kalan genel sorulardan "şu firma bilgisi cevabını yazın" önerisi.

Kural tabanlıdır, model çağırmaz. Bakılan şey: asistanın "genel soru: hazır cevap yok" diye size bıraktığı mailler. Bu maillerin
metni (saklama süresi dolmadıysa) sabit bir anahtar kelime tablosuyla hazır firma bilgisi konularına eşlenir. Cevabı boş olan konu
yeterince sık soruluyorsa o konunun cevabını yazmanız önerilir.

Çıktıda mail metni, ad ya da adres yoktur; yalnız konu ve sayı. Öneri yalnız bir sayımdır: cevabı yazmanın doğru olup olmadığına
karar vermez. Asistan cevabı yine yazdığınız metinle, aynen verir.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from .company_info import InfoTopic
from .db import epoch
from .models import Email
from .prefilter import _fold
from .stats import ensure_schema

REASON = "genel soru: hazır cevap yok"
MIN_COUNT = 2  # bir konu için öneri vermek için en az bu kadar mail
MAX_SCAN = 2000

# Hazır konular için anahtar parçalar (_fold edilmiş metinde aranır). Kasıtlı olarak kısa ve belirgin tutuldu; yanlış eşleşme
# yerine eşleşmeme (öneri çıkmaması) tercih edilir.
KEYWORDS: dict[str, tuple[str, ...]] = {
    "hakkimizda": ("ne is yap", "hakkinizda", "firmaniz hakkinda", "kimsiniz", "ne satiyorsunuz"),
    "adres": ("adres", "neredesiniz", "konum", "yol tarifi", "magaza nerede", "depo nerede", "elden teslim alabilir"),
    "saatler": ("calisma saat", "kacta acil", "kaca kadar acik", "hafta sonu acik", "pazar gunu acik", "cumartesi acik", "mesai"),
    "iletisim": ("telefon numar", "whatsapp", "nasil ulasabilir", "arayabilir", "iletisim"),
    "kargo": ("kargo", "teslimat", "kac gunde gel", "gonderim ucret", "nakliye", "sevkiyat"),
    "iade": ("iade", "degisim", "geri gonder", "yanlis urun"),
    "odeme": ("odeme", "havale", "eft", "kredi kart", "taksit", "kapida ode", "fatura"),
}


def _text(raw: str) -> str:
    email = Email.model_validate(json.loads(raw))
    return _fold(f"{email.subject}\n{email.text}")


def suggestions(conn: sqlite3.Connection, since: datetime, topics: list[InfoTopic]) -> dict[str, object]:
    """`since`ten beri "hazır cevap yok" diye size kalan genel soruları konulara eşler.

    suggestions: cevabı BOŞ konular (yazılırsa asistan kendisi cevaplar), sayıya göre azalan, en az MIN_COUNT mail.
    missed: cevabı YAZILI olduğu halde asistanın seçmediği konular (cevap yazılı, yine de mail size kaldı): ifadeyi kontrol edin.
    unmatched: hiçbir konuya eşlenemeyen mail sayısı; metni saklama süresi nedeniyle silinmiş olanlar `expired` içinde ayrı sayılır.
    En son MAX_SCAN kayda bakılır.
    """
    ensure_schema(conn)
    rows = conn.execute(
        "SELECT mails.email_json FROM mail_outcome o LEFT JOIN mails ON mails.id = o.mail_id "
        "WHERE o.at >= ? AND o.reasons LIKE ? ORDER BY o.id DESC LIMIT ?",
        (epoch(since), f"%{REASON}%", MAX_SCAN)).fetchall()
    by_id = {t.id: t for t in topics}
    counts: dict[str, int] = {}
    unmatched = expired = 0
    for (raw,) in rows:
        if raw is None:
            expired += 1
            continue
        text = _text(raw)
        hit = [tid for tid, words in KEYWORDS.items() if tid in by_id and any(w in text for w in words)]
        if not hit:
            unmatched += 1
        for tid in hit:
            counts[tid] = counts.get(tid, 0) + 1
    empty, written = [], []
    for tid, n in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if n < MIN_COUNT:
            continue
        item = {"id": tid, "question": by_id[tid].question, "count": n}
        (written if by_id[tid].answer.strip() else empty).append(item)
    return {"total": len(rows), "suggestions": empty, "missed": written, "unmatched": unmatched, "expired": expired}
