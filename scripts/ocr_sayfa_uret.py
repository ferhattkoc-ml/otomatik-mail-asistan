"""Gerçek fotoğraf ölçümü için yazdırılacak sipariş sayfaları üretir (vida kataloğu, katalog kodu + adet).

Kullanım: python scripts/ocr_sayfa_uret.py <çıktı_klasörü> [sayfa_sayısı]
Çıktı: sayfa_01.png ... , sayfalar.pdf (hepsi tek PDF, yazdırmak için), dogru.json (her sayfanın doğru kalemleri).
Sayfaları yazdırıp telefonla farklı koşullarda çekin, sonra: python scripts/ocr_olc.py <fotoğraf_klasörü> <çıktı_klasörü>/dogru.json
Sayfalar sabit tohumla üretilir; aynı komut aynı sayfaları verir."""
from __future__ import annotations

import csv
import json
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONTS = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
W, H = 1240, 1754   # A4, 150 dpi


def font(size: int):
    for p in FONTS:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def main() -> None:
    out = Path(sys.argv[1])
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    out.mkdir(parents=True, exist_ok=True)
    with open(ROOT / "data" / "ornek" / "vida_katalog.csv", encoding="utf-8") as f:
        codes = [r["kod"] for r in csv.DictReader(f)]
    rng = random.Random(2026)
    truth, pages = {}, []
    for i in range(1, n + 1):
        rows = rng.randint(3, 8)
        picked = rng.sample(codes, min(rows, len(codes)))
        items = [(c, str(rng.choice([10, 20, 50, 100, 200, 500, 1000, 2500]))) for c in picked]
        size = 44 if i <= n - 4 else 30       # son 4 sayfa küçük yazıyla: daha zor
        img = Image.new("RGB", (W, H), "white")
        d = ImageDraw.Draw(img)
        d.text((100, 90), f"SİPARİŞ LİSTESİ  /  sayfa_{i:02d}", font=font(34), fill="black")
        y = 220
        d.text((100, y), "Kod", font=font(size), fill="black")
        d.text((560, y), "Adet", font=font(size), fill="black")
        y += size * 2
        for code, qty in items:
            d.text((100, y), code, font=font(size), fill="black")
            d.text((560, y), qty, font=font(size), fill="black")
            y += int(size * 1.9)
        pages.append(img)
        img.save(out / f"sayfa_{i:02d}.png")
        truth[f"sayfa_{i:02d}"] = [{"kod": c, "adet": q} for c, q in items]
    pages[0].save(out / "sayfalar.pdf", save_all=True, append_images=pages[1:])
    (out / "dogru.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{n} sayfa üretildi: {out}  (yazdırmak için sayfalar.pdf)")


if __name__ == "__main__":
    main()
