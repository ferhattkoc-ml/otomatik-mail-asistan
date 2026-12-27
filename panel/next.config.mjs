// Panel ve API aynı kökenden konuşur: /api/* istekleri Python API'ye yönlendirilir.
// Böylece oturum çerezi (HttpOnly, SameSite=Strict) çapraz köken ayarı olmadan çalışır.
const API = process.env.POSTA_API_URL ?? "http://127.0.0.1:8000";

/** @type {import('next').NextConfig} */
const nextConfig = {
  devIndicators: false,
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API}/api/:path*` }];
  },
};

export default nextConfig;
