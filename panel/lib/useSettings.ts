"use client";

import { useCallback, useEffect, useState } from "react";
import { api, Settings, Unauthorized } from "./api";

/** Ayar sayfalarının ortak durumu: yükleme, "işlem sürüyor", başarı ve hata mesajları. */
export function useSettings() {
  const [s, setS] = useState<Settings | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setS(await api<Settings>("/api/settings")); }
    catch (e) { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Ayarlar alınamadı."); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  /** İşlemi çalıştırır; başarıda `done` mesajını gösterir ve ayarları yeniler. */
  async function run(action: () => Promise<unknown>, done: string, failure = "İşlem yapılamadı. Girdileri kontrol edin.") {
    setBusy(true); setError(""); setMessage("");
    try { await action(); setMessage(done); await load(); }
    catch { setError(failure); }
    setBusy(false);
  }
  return { s, load, run, busy, setBusy, message, setMessage, error, setError };
}
