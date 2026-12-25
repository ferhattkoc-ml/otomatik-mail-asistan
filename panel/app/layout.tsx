import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = { title: "Posta Asistan", description: "Katalog destekli e-posta asistanı paneli" };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="tr">
      <body>{children}</body>
    </html>
  );
}
