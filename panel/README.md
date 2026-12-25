# Panel (Next.js)

Posta Asistan'ın yönetim ekranı. API ile aynı kökenden konuşur: `/api/*` istekleri Python API'ye yönlendirilir.

```bash
# 1) API: önce yönetici hesabı (parola sorulur), sonra sunucu
posta yonetici --kullanici yonetici
posta sunucu --port 8000 --guvenli-cerez-kapat     # son bayrak yalnız yerel http için

# 2) Panel geliştirme
cd panel && npm install && npm run dev              # http://localhost:3000
```

Üretim derlemesinde API adresi **derleme anında** sabitlenir: `POSTA_API_URL=http://127.0.0.1:8000 npm run build`.
Adres verilmezse varsayılan `http://127.0.0.1:8000`'dir; başka bir servis o portta çalışıyorsa panel ona konuşur.

Renk, boşluk ve yarıçap değerleri yalnız `app/globals.css` içindeki değişkenlerdedir; bileşenlerde sabit değer yazılmaz.
