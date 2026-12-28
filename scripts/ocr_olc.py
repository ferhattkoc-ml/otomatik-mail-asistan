"""Gerçek fotoğraflarla ek okuma (OCR) ölçümü.

Kullanım: python scripts/ocr_olc.py <fotoğraf_klasörü> <dogru.json> [--json sonuc.json]
Dosya adında `sayfa_NN` geçmelidir (ör. sayfa_03_loş.jpg); doğru kalemler dogru.json'dan eşlenir. Her fotoğraf gerçek hat
(`read_attachments`, Tesseract) ile okunur ve üç sonuçtan birine ayrılır:
  doğru      : okundu ve kalemler/adetler doğru
  devredildi : okunamadı, insana devredilir (güvenli sonuç)
  YANLIŞ     : okundu ama kalemler/adetler yanlış (tehlikeli sonuç; hedef 0)
Ölçüm model çağırmaz, veri makineden çıkmaz."""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from posta.attachments import encode, read_attachments  # noqa: E402
from posta.catalog_source import SqliteCatalog  # noqa: E402
from posta.models import Attachment, Email  # noqa: E402
from posta.ocr import available, default_engine  # noqa: E402
from posta.profile import load_profile  # noqa: E402

EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".heic": "image/heic", ".webp": "image/webp"}


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    folder, truth_path = Path(args[0]), Path(args[1])
    out_json = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
    if not available():
        raise SystemExit("Tesseract hazır değil (brew install tesseract tesseract-lang; pip install 'posta-asistan[ek]')")
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    profile = load_profile(ROOT / "profiles" / "vida.yaml")
    catalog = SqliteCatalog.from_profile(profile)
    with open(ROOT / "data" / "ornek" / "vida_katalog.csv", encoding="utf-8") as f:
        by_code = {r["kod"]: r for r in csv.DictReader(f)}
    engine = default_engine()
    rows, counts = [], {"doğru": 0, "devredildi": 0, "YANLIŞ": 0}
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in EXT:
            continue
        m = re.search(r"sayfa[_-]?(\d+)", p.name, re.I)
        if not m or f"sayfa_{int(m.group(1)):02d}" not in truth:
            print(f"atlandı (sayfa numarası yok): {p.name}")
            continue
        sid = f"sayfa_{int(m.group(1)):02d}"
        data = p.read_bytes()
        email = Email(message_id="<o@x>", sender="a@b.c", subject="Sipariş", text="",
                      attachments=[Attachment(filename=p.name, content_type=EXT[p.suffix.lower()], size=len(data), data=encode(data))])
        res = read_attachments(email, profile, catalog, engine)
        want = sorted((by_code[t["kod"]]["cap_mm"], by_code[t["kod"]]["boy_mm"] or "", by_code[t["kod"]]["tur"], t["adet"]) for t in truth[sid])
        if res is not None and res.ok:
            got = sorted((str(i.get("cap_mm") or ""), str(i.get("boy_mm") or ""), str(i.get("tur") or ""), str(i.get("adet") or "")) for i in res.items)
            kind = "doğru" if got == want else "YANLIŞ"
            note = "" if kind == "doğru" else f"beklenen {len(want)} kalem, okunan {len(got)}"
        else:
            kind, note = "devredildi", "; ".join(res.reasons) if res else "ek görülmedi"
        counts[kind] += 1
        rows.append({"dosya": p.name, "sonuc": kind, "not": note})
        print(f"{kind:11} {p.name}  {note}")
    n = sum(counts.values())
    if n:
        print(f"\n{n} fotoğraf | doğru {counts['doğru']} ({counts['doğru']/n:.0%}) | devredildi {counts['devredildi']} ({counts['devredildi']/n:.0%}) | YANLIŞ {counts['YANLIŞ']} ({counts['YANLIŞ']/n:.0%})")
    if out_json:
        Path(out_json).write_text(json.dumps({"sayilar": counts, "satirlar": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
