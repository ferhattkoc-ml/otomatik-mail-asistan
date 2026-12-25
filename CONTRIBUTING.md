# Katkı rehberi

## Kurulum ve test

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest -q              # tüm testler model anahtarı olmadan çalışır
ruff check src tests
cd panel && npm ci && npx tsc --noEmit
```

Testler gerçek model, posta sunucusu veya internet çağırmaz (sahte aktarım katmanları kullanılır). Yeni özellik testle gelir; bir hatayı düzeltirken önce hatayı yakalayan test yazın.

## Neler katkı olabilir

- **Sektör profili** (`profiles/*.yaml`) ve örnek katalog/mailler: alanlar, eşanlamlılar, birim grupları. Örnek verileri **sentetik** tutun; gerçek müşteri verisi eklemeyin.
- **Sözlük ifadeleri:** eşanlamlılar profilde tanımlanır. Çok sözcüklü ifadeler (ör. "paslanmaz çelik") ayrıca, tam kalıp olarak eklenmelidir; sistem tek tek sözcüklerden tahmin yürütmez. Sözlükte olmayan ifade uydurulmaz, soru sorulur.
- **Şablonlar** (`templates/*.yaml`): cevap metni modelden değil buradan gelir.
- Dil dosyaları (İngilizce vb.): ilk sürüm yalnız Türkçe; dil dosyaları kodda değişiklik gerektirmeden eklenebilmeli.

## Kurallar

- Cevaplarda uydurma yok: fiyat/stok yalnız katalogdan; model çıktısı mailde doğrulanabilmeli.
- Güvenli taraf: şüphede otomatik cevap yerine insana devir.
- Sırlar, müşteri içeriği ve kişisel veri günlüğe, denetim kaydına veya testlerin sabit verisine yazılmaz.
- Ölçüm: anlama katmanını etkileyen değişiklikte `posta olc --bolum dev` ile ölçüp sonucu PR'a yazın. **Test kümesine (`--bolum test`) bakılmaz**; ayarlar dev üzerinde yapılır.
- Kod stili: `ruff` temiz, tür ipuçları, Türkçe kullanıcı metinleri, kısa fonksiyonlar. Yorumlar "ne"yi değil "neden"i anlatır.
- Commit: küçük ve tek amaçlı; mesaj ne değiştiğini ve nedenini anlatır.

## Pull request

Açıklamada: ne değişti, neden, nasıl test edildi, bilinen sınır. CI (pytest, ruff, panel tür denetimi) yeşil olmadan birleştirilmez.
