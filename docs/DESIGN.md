# DESIGN.md: Panel tasarım kuralları

Panel (Next.js) bu dosyadaki kurallara göre yazılır. Yeni ekran veya bileşen eklerken önce buraya bakılır, kural yoksa önce buraya eklenir.

## İlkeler

1. **Önce durum:** Ekranın ilk işi "bugün ne oldu" sorusunu cevaplamak (gönderildi, taslak, devir, maliyet).
2. **Renk yalnız anlam taşır:** Arayüz siyah-beyaz-gridir. Renk sadece durum göstermek için kullanılır. Vurgu rengi yoktur, birincil buton siyahtır (koyu temada beyaz).
3. **Sade çizgi dili:** 1 px çizgi, 4 px köşe, gölge yok, gradyan yok, blur yok.
4. **Sektörden bağımsız:** Arayüzde vida, SaaS gibi bir sektöre ait görsel veya metin yoktur. Sektör bilgisi profilden gelir.
5. **Türkçe öncelikli, sade dil:** Teknik terim yerine işletme sahibinin diliyle yazılır ("devir" yerine "ekibe aktarıldı" gibi karşılıklar metin dosyasında tutulur).
6. **Güven gösterilir:** Her cevabın yanında hangi katalog kaydından geldiği görünür.

## Renk

CSS değişkenleri olarak tanımlanır (Tailwind ve shadcn/ui bu değişkenleri okur).

| Rol | Açık | Koyu |
|---|---|---|
| `--bg` zemin | `#F7F7F6` | `#0E0E0E` |
| `--surface` kart | `#FFFFFF` | `#161616` |
| `--border` çizgi | `#DDDDDA` | `#2A2A2A` |
| `--text` metin | `#111111` | `#F1F1EF` |
| `--muted` ikincil metin | `#6A6A66` | `#9C9C97` |
| `--primary` birincil buton | `#111111` | `#F1F1EF` |
| `--primary-fg` buton metni | `#FFFFFF` | `#0E0E0E` |

Durum renkleri (yalnız rozet, simge ve grafik için):

| Durum | Metin açık | Zemin açık | Metin koyu | Zemin koyu |
|---|---|---|---|---|
| Başarılı (gönderildi) | `#1F7A45` | `#E4F2EA` | `#4CC38A` | `#10261A` |
| Uyarı (taslak, dikkat) | `#9A6200` | `#FAEFD6` | `#E8A93B` | `#2B2210` |
| Hata / devir | `#B3261E` | `#FADFDC` | `#F07878` | `#2E1614` |

Kurallar:
- Anlam yalnız renkle verilmez. Her rozette metin, tercihen simge de bulunur.
- Metin ve zemin çiftleri en az 4,5:1 kontrast sağlar (büyük metinde 3:1). Değerler uygulama sırasında bir kontrast aracıyla doğrulanır, geçmeyen değer bu tabloda düzeltilir.
- Hex değeri bileşen içine yazılmaz, yalnız değişken kullanılır.

## Tipografi

- **Arayüz çerçevesi mono:** Başlık, etiket, sayı, tablo ve düğme metni eşit aralıklı yazı tipiyle (`ui-monospace` yığını, istenirse JetBrains Mono).
- **Okunacak uzun metin sans:** Mail içeriği ve taslak gövdesi sistem sans yazı tipiyle, çünkü uzun metin monoda yorucudur.
- Sayılar her yerde tek aralıklı (`tabular-nums`), böylece tablolar ve maliyet sütunları hizalı kalır.
- Ölçek: 12 / 14 / 16 / 20 / 28. Gövde en az 14 px. Satır aralığı 1,45-1,6.

## Boşluk ve şekil

- Boşluk ritmi 4 px: 4, 8, 12, 16, 24, 32.
- Köşe yarıçapı 4 px (yalnız rozet 3 px). Daire yok, hap şekli yok.
- Kartlar çizgiyle ayrılır, gölge kullanılmaz.
- Yoğunluk: tablo satırı 40 px, dokunmatik hedefler en az 44 px.

## Bileşenler

- **Durum rozeti:** Simge + kısa metin. Gönderildi, Taslak, Devredildi, Bekliyor (gecikme penceresi), İptal edildi, Talep hazır.
- **Birincil / ikincil düğme:** Birincil dolu siyah, ikincil çizgili. Bir ekranda tek birincil eylem.
- **Taslak kartı:** Solda gelen mail, sağda taslak, altında "kaynak satır" (katalogdaki kayıt) ve tek tık eylemler (Gönder, Düzenle, Devret).
- **Sayı kartı:** Etiket (küçük, ikincil) + büyük sayı. Karşılaştırma varsa küçük fark göstergesi.
- **Tablo:** Sıralanabilir sütun başlıkları (`aria-sort`), satır vurgusu çizgiyle, boş durumda açıklama.
- **Gönderim sayacı:** Bekleme penceresindeki mailde geri sayım ve "İptal et" düğmesi.
- **Boş / hata / yükleniyor:** Her liste için üçü de tanımlıdır. Hata mesajı nedeni ve çözümü söyler. Yükleniyor durumunda iskelet kullanılır, uzun süre dönen simge değil.

## Ekranlar

| Ekran | Amaç | Ana eylem |
|---|---|---|
| Bugün | Bekleyen işlerin özeti: yeni talep, onay bekleyen cevap, gönderilemeyen | Taslaklara git |
| Müşteri talepleri | Asistanın hazırladığı talepler: ürün, adet, toplam, iletişim bilgisi, görüşme geçmişi | Ara / Durumu değiştir (yeni, arandı, teklif verildi, sipariş onaylandı, kapandı) |
| Giden mailler | Onay bekleyen taslaklar ve gönderilemeyenler | Onayla ve gönder / Düzenle / Sil |
| Müşteriler | Yazan kişiler, mail ve talep sayısı | Adrese göre ara |
| Katalog | Ürün kayıtları: arama, sıralama, süzgeç, ayrıntı paneli | CSV yükle, toplu fiyat/stok düzenle, CSV indir |
| Stok programı, Firma bilgileri, Müşteri fiyatları | Katalog dışındaki ürün bilgisi kaynakları | Bağla / Cevap yaz / Fiyat tanımla |
| İstatistik, Haftalık özet | Sayılar, konular, neden dağılımı; haftalık kartlar | Dönem seç, PDF veya Excel indir |
| Maliyet | İş ve model başına maliyet, günlük döküm | Dönem seç, fiyat gir |
| Kullanıcılar ve roller | Kullanıcı listesi; hazır ve özel roller, alan alan izin | Rol oluştur, kullanıcıya ata |
| Yapay zekâ servisi | Sağlayıcı, model, anahtar, iş başına model | Seç, anahtarı gir |
| Ayarlar | Mail kutusu, otomatik gönderim, katalog kaynağı, teklif, web formu, bildirimler | Kaydet |
| Gizlilik, Etkinlik geçmişi | Saklama süresi, veri silme; kim ne yaptı | Süre belirle / Gönderici verisini sil |

## Erişilebilirlik

- Tüm eylemler klavye ile yapılabilir, odak halkası her zaman görünür.
- Düğme ve bağlantılar anlamlı etiket taşır, yalnız simgeli düğmede `aria-label` bulunur.
- Hareket en aza indirilir (150 ms, yalnız durum geçişi). `prefers-reduced-motion` desteklenir.
- Açık ve koyu tema birlikte tasarlanır ve ikisi de test edilir. Sistem ayarı varsayılandır.
- Okunan sayıların birimi her zaman yazılır (TL, adet, token, $).

## Teknik

Next.js, Tailwind ve shadcn/ui. Bileşenler shadcn temelinden alınıp bu belgedeki değişkenlere bağlanır. Yeni bir bileşen kütüphanesi eklenmez.
