# Kurulum

İki yol var: Docker ile (en kısa) veya elle.

## 1. Docker ile deneme

Gerekenler: Docker ve Docker Compose. Model anahtarı ve gerçek posta kutusu **olmadan** da demo çalışır (sentetik örnek mailler, kayıtlı model yanıtları).

```bash
cp .env.example .env
# .env içinde: POSTA_ANAHTAR (aşağıdaki komutla üretin) ve POSTA_YONETICI_PAROLA (en az 12 karakter) doldurun
docker compose run --rm --no-deps api python -c "from posta.settings_store import generate_master_key as g; print(g())"
docker compose up --build
```

Panel: http://127.0.0.1:3000 · `yonetici` ve `.env`'deki parola ile girin. `POSTA_DEMO=1` ise ilk açılışta 9 örnek mail, görüşmeler, talepler ve katalog hazırdır.

- Portlar yalnız bu bilgisayara açıktır (`127.0.0.1`).
- Veri `veri` adlı Docker biriminde (`/veri/posta.db`) durur; `docker compose down` silmez, `down -v` siler.
- `docker-compose.yml` yerel `http` için çerezdeki `Secure` işaretini kapatır (`--guvenli-cerez-kapat`). **Gerçek kullanımda HTTPS'li bir ters vekil kullanın ve bu bayrağı kaldırın.**
- Ters vekil arkasında istemci adresi doğru görünmeyebilir (giriş denemesi sınırı adres başınadır); bilinen sınırdır, README'de listelidir.

### Sektör seçimi

Sektör bir profil dosyasıdır (`profiles/*.yaml`). `.env`'de `POSTA_PROFIL` ile kısa adını yazın (varsayılan `vida`); elle kurulumda `posta sunucu --profil oto_yedek_parca` gibi. Hazır olanları görmek için `posta profiller`.
Katalog, panelde "Ürün ekle" formu ve müşteriye sorulacak sorular seçilen profile göre kurulur. Demo verisi (`POSTA_DEMO=1`) her hazır sektörde yüklenir (8-9 örnek mail, kayıtlı yanıtlar).

### Gerçek posta kutusu

1. Panel > **Yapay zekâ servisi** (menüde Ayarlar'ın üstünde): model sağlayıcısı, model ve API anahtarı. Panel > **Ayarlar > Mail kutusu**: IMAP/SMTP veya Google/Microsoft OAuth ve firma adı.
2. Çalıştırıcıyı başlatın: `docker compose --profile calistirici up -d`.
3. Başlamadan önce `docs/EPOSTA-GUVENLIGI.md` (SPF/DKIM/DMARC) ve `docs/VERI-SAKLAMA.md` dosyalarını okuyun. Cevapların otomatik gitmesini istemiyorsanız `.env`'de `POSTA_OTOMATIK_GONDERIM=0` yapın.

## 2. Elle kurulum

Gerekenler: Python 3.11+, Node 20+.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[api]"
export POSTA_ANAHTAR=$(python -c "from posta.settings_store import generate_master_key as g; print(g())")   # güvenli bir yere kaydedin
posta yonetici --kullanici yonetici          # parola sorulur
posta demo --veritabani posta.db             # isteğe bağlı: örnek veri (boş veritabanına)
posta sunucu --veritabani posta.db --guvenli-cerez-kapat &      # yerel http için; HTTPS'te bayrağı kaldırın
cd panel && npm ci && POSTA_API_URL=http://127.0.0.1:8000 npm run build && npm start
```

`POSTA_API_URL` panelin derlendiği anda sabitlenir (API başka adresteyse yeniden derleyin). Çalıştırıcı: `posta calistir --veritabani posta.db`.

## Ana anahtar (`POSTA_ANAHTAR`)

Panelde girilen API anahtarı, mail parolası ve OAuth jetonları bu anahtarla şifrelenir; anahtar veritabanında değil ortam değişkenindedir. Veritabanını yedekleyenin anahtarı da ayrıca saklaması gerekir. Anahtar kaybolursa kayıtlı sırlar okunamaz, panelden yeniden girersiniz (kullanıcılar ve talepler etkilenmez).

### Stok programına bağlanmak (konteynerden)

Panel > Ürün bilgisi > Stok programı. İmaja PostgreSQL ve MySQL sürücüleri varsayılan olarak girer (`POSTA_EKLER=api` ile çıkarılır, imaj küçülür).
Konteynerin içinden `127.0.0.1` konteynerin kendisidir: bilgisayarınızdaki bir veritabanı için `host.docker.internal`, ağdaki bir sunucu için onun adresi yazılır. Bunlar "bu bilgisayarın dışı" sayıldığından bağlantı **şifreli** olmak zorundadır (veritabanı TLS sunmalı); şifresiz bağlantı yalnız aynı makinede (loopback) kabul edilir. Ayrıntı: `docs/BAGLAYICI.md`.

## Doğrulama durumu

2026-12-26, Docker 29 / Compose 5 ile denendi: `docker compose up --build` iki imajı da derler (api, panel); api sağlıklı olur, ilk kurulumda yönetici hesabı ve demo verisi yüklenir, panelde giriş ve Stok programı sayfası çalışır, konteyner içinden PostgreSQL sürücüsü yüklüdür ve sunucuya TLS kuralı uygulanır.
**Denenmedi:** `calistirici` profili (gerçek posta kutusuyla), HTTPS'li ters vekil, Apple Silicon dışındaki mimariler. İlk kurulumda sorun çıkarsa sorun olarak bildirin.
