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

## Hazır bağlayıcı: PostgreSQL

`connectors/postgres.py` ayarsız çalışır; yalnız iki sorgu yazarsınız. Sürücü isteğe bağlı pakettir:

```bash
pip install "posta-asistan[postgres]"        # Docker'da: docker build --build-arg EKLER=api,postgres ...
export STOK_DB_PAROLA=...                    # parola ortam değişkeninden okunur, ayara yazılmaz
posta baglayici dene --ad postgres \
  --secenek host=db.sirket.ic --secenek veritabani=stok --secenek kullanici=posta_okur \
  --secenek parola_ortam=STOK_DB_PAROLA --secenek sslmode=verify-full \
  --secenek "stok_sorgusu=SELECT kod, SUM(eldeki - rezerve) FROM depo_stok GROUP BY kod"
```

- `stok_sorgusu`: tam iki sütun verir (ürün kodu, satılabilir miktar). Aynı kod iki satırda gelirse hata verir; `GROUP BY` kullanın.
- `urun_sorgusu` (isteğe bağlı): profilin katalog sütun adlarıyla ürün satırları verir.
- Veritabanında **yalnız SELECT yetkili** bir kullanıcı açın. Bağlayıcı ayrıca bağlantıyı salt okunur açar, sorguyu 30 sn ve 100.000 satırla sınırlar.
- Adres bu bilgisayarın dışındaysa en az `sslmode=require` gerekir. Link-local (bulut meta veri adresi dahil), çok noktaya yayın ve ayrılmış adreslere bağlanılmaz.
- Sorgu tek bir SELECT olmalı; ayar değeri en çok 500 karakterdir.
- Denemek için gerçek program gerekmez: `scripts/sahte_stok_postgres/` Docker'da sahte bir PostgreSQL stok veritabanı kurar.

## Hazır bağlayıcı: MySQL

`connectors/mysql.py` PostgreSQL bağlayıcısıyla aynı mantıkla çalışır (MySQL 5.7.8 ve sonrası; MariaDB desteklenmez):

```bash
pip install "posta-asistan[mysql]"           # Docker'da: docker build --build-arg EKLER=api,mysql ...
posta baglayici dene --ad mysql \
  --secenek host=db.sirket.ic --secenek veritabani=stok --secenek kullanici=posta_okur \
  --secenek parola_ortam=STOK_DB_PAROLA --secenek sslmode=verify-full --secenek ssl_ca=/etc/ssl/ca.pem \
  --secenek "stok_sorgusu=SELECT kod, SUM(eldeki - rezerve) FROM depo_stok GROUP BY kod"
```

Farklar: `sslmode` değerleri `disable | require | verify-ca | verify-full` (`prefer` yok); `verify-ca` ve `verify-full` için `ssl_ca` gerekir;
`INTO OUTFILE/DUMPFILE` reddedilir; oturum `READ ONLY` açılır ve sorgu 30 saniyede kesilir. Denemek için `scripts/sahte_stok_mysql/`.

## Hazır bağlayıcı: SQL Server

`connectors/mssql.py`: Logo, Mikro, Netsis gibi programların çoğunun kullandığı Microsoft SQL Server'dan (2012 ve sonrası) okur. Kurulum: `pip install "posta-asistan[mssql]"` (Docker'da compose bunu varsayılan olarak ekler). Sürücü `pymssql`'dir; ayrıca ODBC sürücüsü kurmak gerekmez.

Seçenekler PostgreSQL ve MySQL ile aynıdır (`host`, `port` varsayılan 1433, `veritabani`, `kullanici`, panelde parola, `urun_sorgusu`, `stok_sorgusu`). Farklar:

- **Salt okunur oturum yoktur.** SQL Server bunu oturum düzeyinde sunmaz. Asıl güvence, veritabanında yalnız SELECT yetkili bir giriş açmanızdır (`db_datareader` rolü yeter). Bağlayıcı ek olarak sorguda `INTO`, `OPENROWSET`, `OPENQUERY`, `EXEC`, `INSERT/UPDATE/DELETE` gibi ifadeleri reddeder; ama yetkisi geniş bir kullanıcıyla bağlanmayın.
- **Sertifika doğrulaması yoktur.** `sslmode` yalnız `disable` ya da `require` olabilir. `require` bağlantıyı şifreler ama sunucunun kimliğini doğrulamaz. Adres bu bilgisayarın dışındaysa `require` zorunludur.
- Yalnız SQL Server girişi (kullanıcı adı + parola) desteklenir; Windows kimlik doğrulaması ve adlandırılmış örnek adı (`SUNUCU\ORNEK`) desteklenmez, örneğin portunu yazın.
- Sihirbaz tabloları `dbo` dışındaki şemalar için `sema.tablo` adıyla listeler. Birden çok tabloyu birleştirmek gereken programlarda (örn. stok miktarı ayrı bir bakiye tablosunda, ürün kodu başka tabloda) sorguyu elle yazın.

Denendiği ortam: bu depodaki sahte veritabanı (`scripts/sahte_stok_mssql`, Azure SQL Edge). Gerçek bir SQL Server sürümü ve Logo/Mikro/Netsis veritabanı denenmedi.

## Panelde: Ürün bilgisi → Stok programı

Yönetici panelinde **Stok programı** sayfası şu adımları yürütür: bağlan → alanları eşle → önizle → zamanla ve kaydet. Kayıttan sonra aynı sayfada son çekimin durumu görünür; "Stoğu şimdi çek" ve "Ürünleri şimdi çek" düğmeleri vardır. Ürün güncellemeleri yine **Katalog** sayfasında onayınıza düşer ("onaysız uygula" seçilmedikçe).

## Sütun eşleme sihirbazı (SQL bağlayıcıları)

Sorgu yazmak zorunda değilsiniz. Panelin arkasındaki API şunu yapar:

1. `POST /api/connector/schema`: bağlanır, okunabilir tabloları ve sütunları listeler; sütun adlarından ürün ve stok eşlemesi **önerir** (Türkçe ve İngilizce yaygın adlar: `stok_kodu`, `price`, `rezerve` gibi).
2. Siz eşlemeyi düzeltirsiniz: her katalog sütunu için bir kaynak sütun ya da sabit bir değer (örn. para birimi `TL`).
3. `POST /api/connector/build`: eşlemeyi **gerçek şemaya karşı doğrular** ve SELECT sorgularını üretir. Tablo ve sütun yalnız şemada varsa kullanılır, hepsi tırnaklanır; sabit değerde noktalı virgül kabul edilmez. Üretilen sorgu ekranda gösterilir, isterseniz elle düzeltebilirsiniz.
4. Önizleme ve kayıt, elle yazılmış sorguyla aynı yoldan geçer.

Stok eşlemesinde ürün kodu + miktar (+ isteğe bağlı rezerve) seçilir; aynı ürün birden çok depoda ise miktarlar toplanır. **Satılabilir stok:** programınızda zaten "satılabilir/kullanılabilir stok" sütunu varsa (rezerveyi program düşüyorsa) onu miktar olarak seçip "zaten satılabilir stok" kutusunu işaretleyin; rezerve düşülmez. Sütun adı `satılabilir`, `kullanılabilir` ya da `available` gibiyse sihirbaz bunu kendisi önerir ve kutuyu işaretler. Kutu boşsa seçilen miktar *eldeki* stok sayılır ve rezerve sütunu seçilirse düşülür.
Eşlemede "aktif/pasif" süzgeci yoktur: pasif ürünleri dışarıda bırakmak için sorguyu elle yazın.

## Hazır program şablonları

Panelde Stok programı sayfasında tabloları getirdikten sonra **Hazır program şablonu** seçilebilir. Şablon, bilinen bir programın tablo ve sütun adlarını taşır; panel bunları sizin veritabanınızdaki gerçek şemaya uygular, bulunamayanları listeler ve eşlemeyi doldurur. Şablon yalnız bir öneridir: sorguyu yine sihirbaz üretir, önizleme yine zorunludur.

Her şablonun **doğrulama durumu** vardır. `dogrulandi`: hangi gerçek şemaya karşı denendiği şablonda yazılıdır. `dogrulanmadi`: belgeden ya da tahminden yazılmıştır; panel bunu uyarıyla gösterir. Bu depodaki şablonlar yalnız deneme veritabanına aittir (gerçek bir program değildir).

Şablon eklemek için `program_sablonlari/` klasörüne `<id>.yaml` koyun (dosya adı ve `id` aynı olmalı, küçük harf/rakam/alt çizgi):

```yaml
id: benim_programim
ad: Benim programım
veritabani: postgres          # postgres | mysql
durum: dogrulanmadi           # gerçek şemaya karşı denediyseniz: dogrulandi
aciklama: Kısa not (isteğe bağlı).
dogrulama: Neye karşı denendi ya da neye dayanıyor (zorunlu).
urunler:
  tablo: STOKLAR
  sema: dbo                   # isteğe bağlı
  sutunlar: {kod: STOK_KODU, tur: GRUP, birim_fiyat: FIYAT}   # katalog sütunu: programdaki sütun; kod zorunlu
stok: {tablo: BAKIYE, kod: STOK_KODU, miktar: MIKTAR, rezerve: REZERVE}   # rezerve isteğe bağlı
```

Şablonda SQL yoktur ve kod çalışmaz; bilinmeyen alan içeren ya da bozuk dosya yüklenmez (günlüğe yazılır, panel çalışmaya devam eder). Sunucuda klasör `POSTA_PROGRAM_SABLONLARI` ile değiştirilebilir. **Birleştirmeli şablon.** Ürün kodu, fiyat ya da stok miktarı ayrı tablolardaysa bölüme `birlestir` eklenir (en çok 3). Birleştirilen tablonun sütununa `ad.sutun` diye başvurulur:

```yaml
urunler:
  tablo: KART
  birlestir:
    - {ad: fiyat, tablo: FIYAT, ana: ID, onun: KART_ID}            # ana: bu bölümün tablosundaki sütun, onun: birleştirilen tablodaki sütun
  sutunlar: {kod: KOD, tur: GRUP, birim_fiyat: fiyat.TUTAR}
stok:
  tablo: BAKIYE
  birlestir:
    - {ad: kart, tablo: KART, ana: KART_ID, onun: ID, ic: true}    # ic: true = INNER JOIN (varsayılan LEFT)
  kod: kart.KOD
  miktar: ELDEKI
  rezerve: REZERVE
```

Birleştirmeli şablonda panel eşleme önerisi yerine **hazır SELECT sorgularını** üretir ve "Sorguları elle yazmak istiyorum" bölümüne koyar; önizleyip kontrol edersiniz. Sorgu yine yalnız gerçek şemada bulunan tablo ve sütunlardan, sabit takma adlarla (t0, j1...) kurulur. Birleştirilen tablo ürün başına tek satır vermeli; vermezse aynı kod birden çok kez gelir ve önizleme/katalog doğrulaması bunu gösterir. Süzgeç (WHERE) ve hesaplanmış sütun desteklenmez; gerekiyorsa sorguyu elle yazın. Örnekler: `program_sablonlari/ornek_erp*.yaml`.

## Parola nerede durur?

- Komut satırında: `parola_ortam` seçeneğiyle bir **ortam değişkeninin adı** verilir; parola ayara yazılmaz.
- Panel API'sinde (`PUT /api/connector`): parola gövdede `password` alanıyla gelir, `POSTA_ANAHTAR` ile şifrelenip saklanır, hiçbir cevapta, ayarda veya denetim kaydında görünmez. Alan boş gelirse kayıtlı parola korunur. Ana anahtar yoksa parola saklanmaz (503).
- Bağlayıcıya parola yalnız çalışma anında, bellekte `parola` seçeneği olarak verilir. `parola` adlı seçenek ayara elle yazılamaz.
- Önizleme (`POST /api/connector/test`) hiçbir şey kaydetmez: ilk 10 ürün satırını, hangi sütunların katalog sütunuyla eşleştiğini, boş kalanları ve kullanılmayanları gösterir.

## Stok güncel değilse ne olur?

Her başarılı stok çekiminin saati kaydedilir. Son başarılı çekim `--stok-omru` dakikadan (varsayılan 15) eskiyse, ya da hiç çekim olmadıysa:

- Cevapta **stok sayısı söylenmez**; "güncel stok bilgisini teyit edip size dönüş yapacağız" yazılır.
- Görüşme panelde insana düşer.
- Fiyat ve ürün bilgisi etkilenmez (katalogdan gelir).

Bağlayıcı hata verirse eski stok **sessizce kullanılmaz**; süre dolunca yukarıdaki davranış başlar. Durum `posta baglayici durum` ile görülür.

Bağlayıcı ayarı yoksa hiçbir şey değişmez: stok, katalogdaki `stok_alani` sütunundan gelmeye devam eder.

## Müşteriye stok nasıl söylenir?

Panelde **Stok programı** sayfasının üstündeki karttan seçilir (ayar yoksa varsayılan: bant):

| Seçenek | Cevap | Talep stoktan fazlaysa |
|---|---|---|
| Kesin sayı | "Stokumuzda 36 adet bulunuyor." | Sayıyı söyler, talebin karşılanamadığını bildirir. |
| Var / sınırlı / yok (varsayılan) | "Stokta mevcuttur", "sınırlı sayıda bulunuyor" (eşik ve altı) veya "bulunmuyor"; sayı söylenmez. | Sayı söylenmez; "teyit edip döneceğiz" der ve görüşme insana düşer. |
| Söyleme | Yalnız "kataloğumuzda yer alıyor"; "stokta var" denmez. Stokta görünmüyorsa "teyit edip döneceğiz" der ve görüşme insana düşer. | Aynı. |

"Sınırlı sayıda" eşiği ürünün birimine göre (adet, metre, m²) yönetici tarafından girilir. Stok bilgisi eskiyse hangi seçenek seçili olursa olsun stok söylenmez (bkz. aşağıdaki bölüm). Yeni şablon anahtarları (`kalem_stok_az`, `kalem_stok_yetersiz_bant`) eski şablon dosyalarında yoksa genel metinler kullanılır; dosyalarınız bozulmaz.

## Henüz yok

- SQL Server ve diğer veritabanları için hazır bağlayıcı (PostgreSQL ve MySQL var, yukarıya bakın; diğerleri için örneği kopyalayıp kendi sürücünüzle yazabilirsiniz).
- Müşteri sorarken anlık (canlı) stok sorgusu; stok, dakikalar içinde senkronlanan değerdir.
