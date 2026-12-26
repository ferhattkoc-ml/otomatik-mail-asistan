# Kendi bağlayıcını yaz

Bir **bağlayıcı**, ürünlerinizi ve stokunuzu kendi programınızdan (stok/ön muhasebe programı, veritabanı, dosya) okuyan küçük bir Python dosyasıdır.
Posta Asistan'ın içine bir şey eklemeniz gerekmez; dosyayı sunucudaki `connectors/` klasörüne koyarsınız.

Üç yol vardır, ihtiyacınıza göre seçin:

| Yol | Ne zaman |
|---|---|
| Panelden CSV yükleme, zamanlı CSV/REST/SQLite/webhook ([README](../README.md)) | Programınız CSV veya JSON dışa aktarabiliyorsa; kod yazmak gerekmez |
| **Bağlayıcı yazmak** (bu belge) | Programınızın veritabanına doğrudan bağlanmak, ürünü ve stoku ayrı sıklıkta çekmek, "satılabilir stok"u hesaplamak istiyorsanız |
| Hazır program şablonu | Henüz yok. Doğrulanmış şemayla gelen katkılar kabul edilir (bkz. [CONTRIBUTING](../CONTRIBUTING.md)) |

## Sözleşme

Dosya adı `connectors/<ad>.py` olur (`<ad>`: küçük harf, rakam, alt çizgi; harfle başlar). Dosya şu işlevi tanımlar:

```python
def create(options):          # options: panelden/komuttan gelen {ad: metin} sözlüğü
    return Bagla(options)     # products() ve/veya stock() olan bir nesne
```

Döndürülen nesne şunlardan **en az birini** sağlar:

| Yöntem | Döndürür | Nasıl işlenir |
|---|---|---|
| `products()` | profildeki katalog sütunlarıyla sözlükler (`kod`, `tur`, `cap_mm`, `birim_fiyat`...) | Mevcut katalog kapısından geçer: doğrulama raporu, hatalıysa onay bekler, sürüm olur, geri alınabilir. Seyrek çalışır (en az 15 dakika) |
| `stock()` | `{ürün_kodu: satılabilir_miktar}` | Ayrı stok katmanına yazılır, sürüm açmaz. Sık çalışır (en az 1 dakika) |

Kurallar:

- **Yalnız okuyun.** Bağlayıcı dış sisteme yazmamalı (stok düşmek, sipariş açmak yok).
- **Stok, müşteriye söylenecek sayıdır.** Eldeki miktarı değil, **satılabilir** miktarı verin (eldeki − rezerve). Negatif çıkabilecek hesabı `max(0, ...)` ile sınırlayın.
- Her çağrı **60 saniye** ile sınırlıdır; ürün sayısı en çok 100.000.
- Miktar sayı olmalı (negatif, `NaN`, sonsuz, metin kabul edilmez); aksi halde o stok çekimi reddedilir ve önceki stok korunur.
- Stoklu ürün sayısı birden yarıdan fazla düşerse (en az 10 stoklu üründe) çekim reddedilir: bozuk bir dışa aktarım stoku sıfırlamasın diye.
- Bağlayıcıdan gelen hata mesajı kullanıcıya gösterilmez, yalnız hata türü görünür (mesajda parola/adres olabilir). Ayrıntıyı kendi dosyanızda kendi günlüğünüze yazın.
- Bağlantı parolasını dosyaya yazmayın; `options` ile veya ortam değişkeniyle verin. Bağlayıcı dosyasını sürüm denetimine koyacaksanız parola içermemeli.

## Güvenlik modeli

Bağlayıcı dosyası **sunucuya sizin koyduğunuz güvenilir koddur**; Posta Asistan onu olduğu gibi çalıştırır. Bu yüzden:

- Panelden kod yüklenemez; panelde yalnız hangi bağlayıcının kullanılacağı (adı) seçilir.
- Başkasından aldığınız bağlayıcıyı çalıştırmadan önce okuyun.
- Docker'da `connectors/` klasörü çalıştırıcıya **salt okunur** bağlanır.

## Adım adım: ilk bağlayıcınız

Önce örnekle deneyin; sahte bir stok programı üretir ve ondan okur:

```bash
python scripts/sahte_stok_programi.py /tmp/sahte_stok.db
posta baglayici liste                                   # connectors/ içindekileri listeler
posta baglayici dene --ad ornek_stok --secenek veritabani=/tmp/sahte_stok.db
# ürün: 9 satır okundu
# stok: 9 ürün, 8 tanesi stokta
# hiçbir şey kaydedilmedi.
```

`dene` yalnız okur ve sayar; hiçbir şeyi kaydetmez. Beğendiyseniz ayarlayın:

```bash
posta baglayici ayarla --ad ornek_stok --secenek veritabani=/tmp/sahte_stok.db \
    --stok-aralik 5 --stok-omru 15 --urun-aralik 60
posta baglayici durum        # son çekimlerin sonucu
posta baglayici kapat        # stok yine katalogdaki sütundan gelir
```

Çalıştırıcı (`posta calistir`) açıkken ürünü ve stoku kendisi çeker.

### Kendi dosyanız

1. `connectors/ornek_stok.py` dosyasını `connectors/benim_program.py` olarak kopyalayın.
2. `products()` ve `stock()` içindeki sorguları programınızın tablolarına göre değiştirin. `products()` profilinizdeki sütun adlarını (örn. `profiles/vida.yaml`) döndürmeli; bilmediğiniz sütunu boş bırakabilirsiniz.
3. Dene: `posta baglayici dene --ad benim_program --secenek ...`.
4. Ayarlayın: `posta baglayici ayarla --ad benim_program ...`.

En küçük bağlayıcı (yalnız stok, CSV dosyasından):

```python
import csv
from pathlib import Path


class Dosyadan:
    def __init__(self, path):
        self.path = Path(path)

    def stock(self):
        with open(self.path, newline="", encoding="utf-8") as fh:
            return {r["kod"]: float(r["satilabilir"]) for r in csv.DictReader(fh)}


def create(options):
    return Dosyadan(options["dosya"])
```

## Stok güncel değilse ne olur?

Her başarılı stok çekiminin saati kaydedilir. Son başarılı çekim `--stok-omru` dakikadan (varsayılan 15) eskiyse, ya da hiç çekim olmadıysa:

- Cevapta **stok sayısı söylenmez**; "güncel stok bilgisini teyit edip size dönüş yapacağız" yazılır.
- Görüşme panelde insana düşer.
- Fiyat ve ürün bilgisi etkilenmez (katalogdan gelir).

Bağlayıcı hata verirse eski stok **sessizce kullanılmaz**; süre dolunca yukarıdaki davranış başlar. Durum `posta baglayici durum` ile görülür.

Bağlayıcı ayarı yoksa hiçbir şey değişmez: stok, katalogdaki `stok_alani` sütunundan gelmeye devam eder.

## Henüz yok

- Panelden bağlantı kurma ekranı (şimdilik `posta baglayici` komutu).
- PostgreSQL/MySQL için ayarsız hazır bağlayıcı (şimdilik örneği kopyalayıp kendi sürücünüzle yazarsınız).
- Müşteri sorarken anlık (canlı) stok sorgusu; stok, dakikalar içinde senkronlanan değerdir.
