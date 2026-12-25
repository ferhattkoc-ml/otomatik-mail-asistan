#!/bin/bash
# Örnek maillerin gerçek model yanıtlarını kaydeder (demo bu kayıttan oynatılır).
# Kullanım: ANTHROPIC_API_KEY=... bash scripts/demo_kaydet.sh [profil ...]   (boşsa hazır beş sektör)
set -e
: "${ANTHROPIC_API_KEY:?ANTHROPIC_API_KEY gerekli}"
cd "$(dirname "$0")/.."
for p in ${@:-ayakkabi matbaa telefon_aksesuar mobilya oto_yedek_parca}; do
  out="data/ornek/$p/model_yanitlari.jsonl"
  rm -f "$out"
  .venv/bin/python -m posta.cli demo --profil "$p" --canli --saglayici anthropic --model claude-haiku-5-5 --kaydet "$out" >/dev/null
  echo "$p: $(wc -l < "$out") yanıt kaydedildi"
done
