"""Haftalık özetin PDF çıktısı (yalnız sayımlar; müşteri adı, adres, mail metni yok).

Türkçe harfler (ş, ğ, İ, ı) için pakete gömülü DejaVu Sans yazı tipi kullanılır.
"""

from __future__ import annotations

import io
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_FONTS = Path(__file__).parent / "fonts"
_INTENT = {"stok_ozellik": "Stok / özellik", "fiyat": "Fiyat", "adet_teklif": "Adet / teklif", "genel_bilgi": "Genel bilgi",
           "sikayet": "Şikayet", "diger": "Diğer", "-": "Anlaşılmayan"}
_ACCENT = colors.HexColor("#2549d8")
_registered = False


def _register() -> None:
    global _registered
    if not _registered:
        pdfmetrics.registerFont(TTFont("DejaVu", str(_FONTS / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("DejaVu-Bold", str(_FONTS / "DejaVuSans-Bold.ttf")))
        _registered = True


def _dm(iso: str) -> str:
    return f"{iso[8:10]}.{iso[5:7]}"


def _change(now: int, prev: int) -> str:
    if now == prev:
        return "" if prev == 0 else "önceki haftayla aynı"
    return f"önceki hafta {prev} ({'+' if now > prev else ''}{now - prev})"


def build(w: dict) -> bytes:
    """`measure.weekly` çıktısından PDF baytları üretir."""
    _register()
    cur, prev = w["current"], w["previous"]
    t, p, fate = cur["totals"], prev["totals"], cur["fate"]
    title = ParagraphStyle("t", fontName="DejaVu-Bold", fontSize=18, leading=22, spaceAfter=2)
    sub = ParagraphStyle("s", fontName="DejaVu", fontSize=10, leading=14, textColor=colors.HexColor("#555555"), spaceAfter=10)
    h2 = ParagraphStyle("h", fontName="DejaVu-Bold", fontSize=12, leading=16, spaceBefore=14, spaceAfter=6)
    small = ParagraphStyle("m", fontName="DejaVu", fontSize=8.5, leading=12, textColor=colors.HexColor("#555555"))
    body = ParagraphStyle("b", fontName="DejaVu", fontSize=10, leading=14)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm,
                            title=f"Posta Asistan haftalık özet {w['start']}", author="Posta Asistan")
    story: list = [Paragraph("Haftalık özet", title),
                   Paragraph(f"Geçen hafta ({_dm(w['start'])} - {_dm(w['end'])}.{w['end'][:4]})", sub)]
    if cur["mails"] == 0:
        story.append(Paragraph("Geçen hafta işlenen mail yok.", body))
    else:
        cards = [("İşlenen mail", cur["mails"], _change(cur["mails"], prev["mails"])),
                 ("Asistanın cevapladığı", t["otomatik"], _change(t["otomatik"], p["otomatik"])),
                 ("Taslağa düşen", t["taslak"], _change(t["taslak"], p["taslak"])),
                 ("Size kalan", t["insana"], _change(t["insana"], p["insana"]))]
        lab = ParagraphStyle("l", parent=small, fontSize=8.5)
        num = ParagraphStyle("n", fontName="DejaVu-Bold", fontSize=22, leading=26)
        row = [[Paragraph(c[0], lab), Paragraph(str(c[1]), num), Paragraph(c[2] or "&nbsp;", small)] for c in cards]
        grid = Table([[[*cell] for cell in row]], colWidths=[(doc.width) / 4] * 4)
        grid.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")), ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
                                  ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("TOPPADDING", (0, 0), (-1, -1), 8),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        story += [grid, Paragraph("Giden cevaplar", h2)]
        story.append(_table([["Cevap türü", "Gitti", "İptal / silindi", "Onay bekliyor"],
                             ["Asistanın kendi cevapları", fate["auto"].get("sent", 0), fate["auto"].get("cancelled", 0), "-"],
                             ["Taslaklar", fate["draft"].get("sent", 0), fate["draft"].get("cancelled", 0),
                              fate["draft"].get("pending", 0) + fate["draft"].get("sending", 0)]], doc.width))
        kept = [x for x in cur["topics"] if x["taslak"] + x["insana"] > 0][:5]
        if kept:
            story += [Paragraph("Size en çok kalan konular", h2),
                      _table([["Konu", "Size kalan", "Toplam mail"],
                              *[[_INTENT.get(x["intent"], x["intent"]), x["taslak"] + x["insana"], x["total"]] for x in kept]], doc.width)]
        story += [Spacer(1, 10), Paragraph(f"Cevap gereken: {cur['needs_reply']}, atlanan: {t['elenen']}.", small),
                  Paragraph("Bunlar sayımdır; cevapların doğru olup olmadığını göstermez.", small)]
    doc.build(story)
    return buf.getvalue()


def _table(rows: list[list], width: float) -> Table:
    n = len(rows[0])
    first = width * (0.46 if n == 4 else 0.5)
    rest = (width - first) / (n - 1)
    tbl = Table(rows, colWidths=[first] + [rest] * (n - 1))
    tbl.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "DejaVu"), ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                             ("FONTNAME", (0, 0), (-1, 0), "DejaVu-Bold"), ("TEXTCOLOR", (0, 0), (-1, 0), _ACCENT),
                             ("ALIGN", (1, 0), (-1, -1), "RIGHT"), ("LINEBELOW", (0, 0), (-1, 0), 0.8, _ACCENT),
                             ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#dddddd")),
                             ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return tbl
