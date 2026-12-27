import { NextRequest, NextResponse } from "next/server";

// Yalnız yönlendirme kolaylığı: çerez yoksa giriş sayfasına gönderir.
// Asıl yetki denetimi API'dedir (geçersiz çerezle hiçbir veri dönmez).
// Giriş sayfası çerez var diye atlanmaz: çerez eskimiş olabilir (sunucu oturumu silmiştir); aksi halde "/" ile "/login"
// birbirine sonsuza dek yönlendirir. Geçerli oturumu giriş sayfasının kendisi API'ye sorup anasayfaya geçer.
export function middleware(req: NextRequest) {
  const hasSession = req.cookies.has("posta_session");
  const onLogin = req.nextUrl.pathname === "/login";
  if (!hasSession && !onLogin) return NextResponse.redirect(new URL("/login", req.url));
  return NextResponse.next();
}

export const config = { matcher: ["/((?!api|_next|favicon.ico|icon.png|logo.png).*)"] };
