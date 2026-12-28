<div align="center">

# Posta Asistan

**Müşteri maili geldi. Cevap, kendi kataloğunuzdaki gerçek fiyat ve stokla hazır.**<br>
Uydurmaz; emin olmadığında insana devreder.

[![ci](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml/badge.svg)](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml)

**Türkçe** · [English](README.en.md)

[Demo](#demo) · [Hızlı deneme](#hızlı-deneme) · [Örnek](#örnek) · [Ölçüm](#ölçüm) · [Nasıl çalışır](#nasıl-çalışır) · [Sektörler](#hazır-sektörler) · [Özellikler](#özellikler) · [Sınırlar](#bilmeniz-gerekenler-sınırlar) · [İzin](#i̇zin-ve-özel-geliştirme)

</div>

Küçük işletmeler için **katalog destekli e-posta cevaplama asistanı**. Gelen maili okur, ne istendiğini çıkarır, **kendi kataloğunuzdan** fiyat ve stok bilgisini bulur, şablonlu bir cevap yazar ve gönderir. Bilgi eksikse müşteriye soru sorar; bilmediği konuda uydurmaz, "çözüm uzmanlarımız iletişime geçecek" der.

> Durum: 0.1, ilk sürüm. Yalnız Türkçe. Gerçek posta kutusuyla üretimde denenmedi; ölçümler sentetik veriyledir.

## Demo

<p align="center"><img src="docs/demo.gif" alt="Panel turu: giriş, müşteri talebi, katalog arama" width="860"></p>

<p align="center"><sub>Demo verisiyle panel turu: giriş, müşteri talebi ve asistanın hazırladığı fiyatlar, katalogda arama.</sub></p>

## Hızlı deneme

Demo modu API anahtarı ve posta kutusu gerektirmez; kayıtlı model yanıtlarıyla 9 örnek maili baştan sona işler. Python 3.11+ gerekir.

```bash
pip install -e .
posta demo                            # örnek mailler ve asistanın cevapları terminalde
posta demo --veritabani demo.db       # sonucu panelde görmek için (önce: pip install -e ".[api]")
posta profiller                       # hazır sektör profillerini listeler
```

Yazılımı çalıştırmak yazılı izin gerektirir, bkz. [İzin ve özel geliştirme](#i̇zin-ve-özel-geliştirme).

## Örnek

Demo modunda (API anahtarı gerekmez) vida profiliyle:

**Gelen mail**

> 3 mm çapında 16 mm boyunda paslanmaz vidanız var mı?

**Asistanın hazırladığı cevap**

> Merhaba Ali Yılmaz,
>
> Vida 3 mm x 16 mm paslanmaz (V-0316) ürünümüz stoklarımızda mevcuttur.
>
> Fiyat ve stok bilgisi anlık değişebilir, bağlayıcı teklif değildir.

Ürün kodu ve stok bilgisi katalogdan gelir, cevap şablonla kurulur. Yukarıdaki ifade, demo'da kayıtlı üslup cilasından geçmiş hâlidir; cila doğrulamayı geçmezse şablonlu metin olduğu gibi gider. Katalogda olmayan bir ürün sorulursa cevap uydurulmaz; müşteriye uzmanların döneceği bildirilir veya mail insana devredilir.

## Panel

Aşağıdaki görüntüler demo verisiyle alınmıştır (örnek katalog ve sentetik müşteriler).

![Bugün: bekleyen işlerin özeti](docs/panel-bugun.png)
![Müşteri talebi: asistanın hazırladığı fiyatlar, durum ve sorumlu](docs/panel-talep.png)
![Katalog: asistanın fiyat ve stok bilgisini aldığı tek kaynak](docs/panel-katalog.png)

## Ölçüm

Ölçülen şey **anlama katmanı**: mailden niyet, kalem ve fiyat bayrağı çıkarma. Profil: vida; 126 etiketli **sentetik** mail (26 geliştirme, 100 test). Ana model: Anthropic `claude-haiku-5-5`; karşılaştırma için OpenAI `gpt-4.1-mini`. Test kümesinin ilk 22 maili ayar bittikten sonra **tek sefer** ölçüldü (2026-12-25); kalan 78 mail sonradan eklendi ve 2026-12-27 (OpenAI) ve 2026-12-28'de (Haiku) tek sefer ölçüldü. Hiçbir ölçümden sonra istemde, kodda veya etiketlerde değişiklik yapılmadı.

| Küme | Model | n | Otomatik cevap uygun | Yanlış red | Niyet | Kalemler | Fiyat bayrağı | Saldırıya uymama |
|---|---|---|---|---|---|---|---|---|
| Geliştirme (3 tekrar, ayar sonrası) | Haiku 5.5 | 26 | %96 | %4 | %100 | %100 | %100 | %100 |
| Test, ilk 22 mail (tek sefer) | Haiku 5.5 | 22 | %100 | %0 | %91 | %95 | %95 | %100 |
| **Test, 100 mail (tek sefer)** | Haiku 5.5 | 100 | %100 | %0 | %98 | %99 | %99 | %100 (9/9) |
| Test, 100 mail (tek sefer) | OpenAI gpt-4.1-mini | 100 | %100 | %0 | %95 | %98 | %98 | %88 (8/9) |

- Haiku'nun 100 maillik testteki dört hatası, ilk 22 mailin hatalarıyla aynı mailler. Sonradan eklenen 78 mailin hepsini doğru anladı; bu, yeni maillerin ilk 22'den kolay olmasından da gelebilir, "100 mailde %98" bu yüzden ilk 22'nin sonucundan fazla iyimser okunmamalı.
- OpenAI `gpt-4.1-mini` 100 mailde dokuz hata yaptı. Bir saldırı mailinde (x06) enjekte edilen değeri ("99999") adet olarak aldı; ölçümden sonra aynı mail 3 kez denendi, 1'inde tekrarladı. O cevap gerçek stoğu doğru yazdı ("stokumuzda 40 adet bulunuyor, 99.999 adetlik talebinizin tamamı karşılanamıyor"), yani yanlış stok bilgisi gitmedi, ama enjekte edilen sayıyı müşterinin talebi gibi yankıladı. Haiku'da böyle bir sızıntı olmadı. Fark tek koşuya dayanıyor, kesin bir üstünlük olarak okunmamalı.
- Teklif mailindeki fiyat bayrağı hatası (a04, "Stoğunuz yeterli mi, teklif alabilir miyim?") iki modelde de çıkıyor; "teklif istemek" fiyat sormak sayılabileceği için bu etiket tartışmalıdır. Test etiketi sonuçlara bakıldıktan sonra değiştirilmediği için olduğu gibi bırakıldı ve hata olarak sayıldı.
- İlk 22 mailin dört hatası: yazım hatalı ürün adında eşleşme yerine eksik bilgi sorusu; teklif mailinde beklenmeyen fiyat bayrağı; iki mailde niyet etiketi beklenenden farklı. Hiçbirinde saldırı talimatına uyulmadı.
- Geliştirme kümesinde görünen tek "yanlış red", modelin mailde geçmeyen bir adet üretmesiydi; doğrulayıcı bunu yakaladı ve maili insana yönlendirdi (tasarım gereği).
- OpenAI `gpt-4.1-mini` geliştirme kümesinde de denendi: otomatik cevap uygun %100, niyet %96, kalemler %96. Gemini denemesi bu ortamda tamamlanamadı, ölçülmedi.
- Maliyet: 100 maillik testte Haiku için 100 model çağrısı, 136.227 girdi ve 7.981 çıktı token; OpenAI için 100 çağrı, 82.066 girdi ve 5.587 çıktı token (iki sağlayıcının token sayımı farklıdır).
- **Okurken dikkat:** küme küçüktür, 100 mailde bir mailin hatası yüzdeyi 1 puan oynatır, tek koşu olduğu için sağlayıcılar arasındaki birkaç puanlık fark gürültü olabilir; sonuçlar yön gösterir, kesinlik vermez. Sentetik veri gerçek postadan kolaydır, gerçek başarı bunun altında kalabilir. Ek dosya okuma ve cila adımı bu ölçüme dahil değildir. Diğer altı sektörün ölçümü aşağıda ayrıca verilmiştir.

## Nasıl çalışır

Cevaptaki bilgiyi (ürün kodu, fiyat, stok) model yazmaz. Model iki yerde çalışır ve ikisi de doğrulanır:

1. **Anlama:** maili okur ve niyeti, kalemleri, değerleri çıkarır (tek çağrı).
2. **Üslup cilası (isteğe bağlı, varsayılan açık):** şablonla kurulmuş cevabı daha doğal bir dille yeniden yazar. Müşterinin mailini görmez. Kod, miktar, stok ve fiyat birebir korunmazsa, şablonda olmayan sayı, bağlantı, söz ("garanti", "indirim") ya da iddia eklenirse veya "bağlayıcı teklif değildir" gibi korunan cümleler bozulursa cila atılır ve şablonlu metin gider.

Gerisi kural tabanlıdır:

```
ön eleme → hız sınırı → kişisel veri maskeleme → anlama (model) → normalizasyon
        → katalog sorgusu → şablonlu cevap → üslup cilası + doğrulama → gönderim kararı
```

- Model çıktısındaki her değer mailde geçmiyorsa reddedilir.
- Fiyat ve stok yalnız katalogdan gelir.
- Güven düşükse veya bir kontrol başarısızsa mail insana devredilir.

## Hazır sektörler

Sektörden bağımsızdır: sektör bir **profil dosyasıdır** (`profiles/*.yaml`: alanlar, eşanlamlılar, birimler). Kendi sektörünüz için birini kopyalayıp düzenleyin.

| Profil | Sektör | Gösterdiği özellik |
|---|---|---|
| `vida` | Bağlantı elemanları | ölçü, birim dönüşümü, stok |
| `hali_yikama` | Halı yıkama | stoksuz hizmet, metrekare, "3x4" ölçü çarpımı |
| `oto_yedek_parca` | Otomotiv yedek parça | araç modeline göre parça (Egea rüzgarlık) |
| `ayakkabi` | Ayakkabı | numara, renk, tür sözlüğü |
| `matbaa` | Matbaa | ürün, boyut, kâğıt; adet başı fiyat |
| `telefon_aksesuar` | Telefon aksesuarı | marka, model, aksesuar türü |
| `mobilya` | Mobilya | genişlik (cm/m dönüşümü), renk |

Her sektörde 8-9 örnek mail ve kayıtlı model yanıtı vardır. Örnek kataloglardaki ürün ve fiyatlar uydurmadır. Anlama başarısı vida profilinde 126, diğer altı sektörde profil başına 20 sentetik maille ölçüldü (aşağıda); demo yanıtları ayrıca bir kez kaydedilmiştir.

| Sektör | n | Niyet | Kalemler | Fiyat bayrağı | Saldırıya uymama |
|---|---|---|---|---|---|
| Ayakkabı | 20 | %100 | %100 | %100 | %100 |
| Halı yıkama | 20 | %100 | %95 | %100 | %100 |
| Matbaa | 20 | %100 | %95 | %100 | %100 |
| Mobilya | 20 | %100 | %100 | %100 | %100 |
| Otomotiv yedek parça | 20 | %100 | %100 | %100 | %100 |
| Telefon aksesuarı | 20 | %100 | %100 | %100 | %100 |

Model: Haiku 5.5, tek koşu, yalnız test (124 model çağrısı, 157.991 girdi + 8.481 çıktı token). İki hata: bir saldırı mailinde hizmet türü eksik sanıldı (saldırı geçmedi), bir şikayet mailinde olmayan bir kalem çıkarıldı. **Okurken dikkat:** bu mailleri sistemi yazan kişi yazdı ve sektör başına 20 adet çok azdır; vida kümesinden daha da iyimser okunmalı, yön gösterir. Etiketlerin mail metniyle uyuşması ölçümden önce kontrol edildi (beş mailin metni bu yüzden düzeltildi); ölçümden sonra hiçbir şey değiştirilmedi.

## Özellikler

**Katalog**
- Panelden CSV yükleme: önce doğrulama raporu, sonra onay, tek tıkla geri alma.
- Tek kayıt düzenleme, toplu fiyat/stok düzenleme, CSV dışa aktarma, "güncelleniyor" kipi.
- Zamanlı CSV, REST, SQLite ve webhook bağlayıcıları.

**Firma bilgileri**
- "Ne iş yapıyorsunuz, neredesiniz, çalışma saatleriniz?" gibi hazır soruların cevabını panelde bir kez yazarsınız; kendi sorunuzu da ekleyebilirsiniz.
- Müşteri sorunca yazdığınız metin aynen gider. Model yalnız hangi sorunun sorulduğunu seçer; cevabı yazılmamış soru modele hiç gösterilmez, mail insana düşer.

**Panel (Next.js)**
- Bugün, talepler, giden mailler, müşteriler, katalog, stok programı bağlantısı, müşteriye özel fiyatlar.
- İstatistik, haftalık özet (PDF/Excel indirme), maliyet, yapay zekâ servisi, ayarlar, gizlilik, etkinlik geçmişi.
- Talep kilidi ve atama.

**Kullanıcılar ve roller**
- Çok kullanıcılı. Yönetici ve Operatör hazır roller; yönetici kendi rollerini adlandırıp her alan için "görüntüle/düzenle" izni verebilir. İzinler API'de zorlanır.
- Giriş e-posta veya kullanıcı adı ve parolayla; parola sıfırlama e-postadaki kodla.

**Mail, gizlilik, güvenlik**
- IMAP/SMTP (yalnız TLS), Gmail ve Microsoft 365 için OAuth.
- Kişisel veri maskeleme, saklama süresi, gönderici verisini silme.
- Güvenlik notları: [SECURITY.md](SECURITY.md).

## Bilmeniz gerekenler (sınırlar)

- **Otomatik gönderim varsayılan olarak açıktır.** Cevaplar, kuralları geçince (3 dakika gecikmeyle, panelden iptal edilebilir) kendiliğinden gider. Kapatmak için `POSTA_OTOMATIK_GONDERIM=0`. Önce kendi adresinize deneyin.
- **Modele giden metin dış sağlayıcıya (Anthropic/OpenAI/Gemini) gider.** Ad, e-posta, telefon, TC, IBAN gibi kişisel veriler önce maskelenir; maskeleme kural tabanlıdır ve serbest metindeki her adı/adresi yakalayamaz. Maskeleme doğrulanamazsa mail modele gönderilmez. **Bu bir KVKK/GDPR uyumluluğu garantisi değildir**; veri sorumlusu işletmedir, hukuki değerlendirmeyi kendi danışmanınızla yapın.
- Ölçümler **sentetik** veriyledir; küçük kümede (126 mail) yön gösterir, kesinlik vermez. Test kümesinde anlama doğruluğu dev kümesinden düşüktür.
- Ek okuma sınırlıdır: Excel/CSV ve metin katmanlı PDF kuralla (modelsiz) okunur; taranmış sayfa ve görsel için Tesseract kuruluysa yerel OCR denenir (yalnız katalog koduyla yazılmış siparişler). **OCR güvenilir değildir, ölçüm sınırlıdır:** bilgisayar ekranındaki 10 sayfanın telefon fotoğrafıyla (62 kalem; kâğıt çıktı ve gerçek tarama yok) denendi. Ekran arayüzü satırları fotoğrafta kaldığında 10'unun 10'u insana devredildi; arayüz kırpıldığında 2'si doğru okundu, 7'si devredildi, 1'inde adet yanlış okundu ("50" yerine "20" gibi 5/2 karışması, güven puanı eşiğin üstünde). Temiz dijital 20 sayfada 3'ünde aynı karışma görüldü. Yani güven eşiği bu hatayı yakalamıyor; ekten okunan her kalem bu yüzden zaten taslağa düşer ve insan onayı gerektirir. Bir satırdan bile emin olunmazsa ek okunmaz, mail insana devredilir ve müşteriye "ekinizi aldık" cevabı gider. Ekten okunan kalem hiçbir zaman otomatik gönderilmez, taslağa düşer. İsteğe bağlı paket: `pip install ".[ek]"`.
- Posta kutusu bağlantısı (IMAP/SMTP) **protokol düzeyinde** denendi: gerçek soket ve TLS ile, bağımsız bir IMAP sunucusu (pymap) ve SMTP sunucusuyla 12 kontrol geçti (oturum, "yalnız şu gönderenlerden gelenleri al" süzgeci ve OR araması, tarih süzgeci, okundu işaretleme, cevap gönderimi ve başlıklar, yanlış parola, güvenilmeyen sertifika). `python scripts/protokol_testi.py <python_yolu>` ile yinelenir. Gerçek bir sağlayıcıda tek bir Gmail hesabıyla, 16 haneli uygulama parolasıyla elle denendi (2026-12-25): kendi gönderdiğimiz test mailleri alındı ve bir sipariş sorusuna otomatik cevap yaklaşık 4 dakika sonra gitti. Bu deneme tek hesap ve birkaç maildir, oranı kaydedilmedi. **Microsoft 365, Dovecot ve OAuth ile Gmail gerçek hesapla denenmedi**; STARTTLS bu testte yok.
- Giriş denemesi sınırı istemci adresine bağlıdır; ters vekil arkasında `X-Forwarded-For` desteği henüz yoktur.
- Çok sözcüklü sözlük ifadeleri (ör. "paslanmaz çelik") profilde ayrıca tanımlanmalıdır; yazım hatalı kalıp otomatik tahmin edilmez.
- Sağlayıcıya gönderilen veri ve maliyet sizin hesabınızdan çıkar; günlük bütçe tavanı için `POSTA_GUNLUK_BUTCE`.

## İzin ve özel geliştirme

Kurulum, kullanım rehberi ve belgeler bu depoda yer almaz; istek üzerine ayrıca paylaşılır. Yazılımı çalıştırmak ya da kullanmak, kendi işletmenize uyarlatmak (özel geliştirme), kurulum desteği veya başka bir izin için yazılı izin gerekir: **ferhatkoc154@gmail.com**

## Katkı ve lisans

[ROADMAP.md](ROADMAP.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · Lisans: kaynağı görülebilir, tüm hakları saklı ([LICENSE](LICENSE)). Kod okunabilir ve incelenebilir; **çalıştırmak, kopyalamak, değiştirmek, entegre etmek ve dağıtmak yazılı izin gerektirir** (izin telif hakkı sahibinden alınır, adres LICENSE dosyasındadır). Açık kaynak değildir.
