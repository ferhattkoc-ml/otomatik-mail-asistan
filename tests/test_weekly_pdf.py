from posta.weekly_pdf import build

_TOTALS = {"otomatik": 5, "taslak": 1, "insana": 3, "elenen": 1}
_FATE = {"auto": {"sent": 5, "cancelled": 0}, "draft": {"sent": 1, "cancelled": 0, "pending": 0, "sending": 0}}


def _week(mails):
    cur = {"mails": mails, "needs_reply": 9, "totals": _TOTALS, "fate": _FATE,
           "topics": [{"intent": "sikayet", "total": 2, "otomatik": 0, "taslak": 1, "insana": 1}]}
    return {"start": "2026-12-14", "end": "2026-12-20", "current": cur,
            "previous": {"mails": 0, "needs_reply": 0, "totals": {"otomatik": 0, "taslak": 0, "insana": 0, "elenen": 0}}}


def test_builds_pdf_with_turkish_text():
    pdf = build(_week(10))
    assert pdf.startswith(b"%PDF") and len(pdf) > 3000


def test_empty_week_still_builds():
    assert build(_week(0)).startswith(b"%PDF")
