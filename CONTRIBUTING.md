# Katkı rehberi

**Lisans notu:** bu depo açık kaynak değil, kaynağı görülebilir ve tüm hakları saklıdır ([LICENSE](LICENSE)). Katkı göndermeden önce telif hakkı sahibinden yazılı izin alın; gönderilen katkı LICENSE'ın 5. maddesindeki koşullarla kabul edilir.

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

## Otomatik denetim (CI)

Her pull request ve `main`'e giden her değişiklik GitHub Actions'ta şunlardan geçer; yeşil olmadan birleştirilmez:

| Denetim | Ne yapar | Yerelde |
|---|---|---|
| `python 3.11` ve `3.13` | `ruff check` ve `pytest` | `ruff check src tests && pytest -q` |
| `panel` | tür denetimi ve derleme | `cd panel && npx tsc --noEmit && npm run build` |
| `sektör profilleri ve demo` | her profil yüklenir, her sektörde demo kayıtlı yanıtlarla çalışır | `posta profiller && posta demo --profil <ad>` |
| `docker` | imajlar derlenir (yalnız `docker/`, `src/` vb. değişince) | `docker compose build` |

CI model anahtarı, posta sunucusu ya da internet istemez; fork'tan açılan PR'lar da aynı şekilde çalışır. Gizli bilgi (anahtar, parola) PR'a ya da teste yazmayın. Yeni sektör profili eklerseniz CI onu otomatik dener: profil ve örnek kataloğu temiz yüklenmeli, `data/ornek/<ad>/postalar` ve `model_yanitlari.jsonl` bulunmalı (kayıt için `scripts/demo_kaydet.sh`).

## Pull request

Açıklamada: ne değişti, neden, nasıl test edildi, bilinen sınır. CI (pytest, ruff, panel tür denetimi) yeşil olmadan birleştirilmez.

Her PR'a bakımcı otomatik incelemeci atanır (`.github/CODEOWNERS`). Birleştirme yetkisi yalnız bakımcıdadır; katkı verenler değişikliği kendi fork'larında yapıp PR açar. Güvenlik açıklarını PR veya issue ile değil, [SECURITY.md](SECURITY.md) içindeki özel yolla bildirin.
