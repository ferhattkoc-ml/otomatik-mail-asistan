"use client";

import { ReactNode, useEffect, useState } from "react";
import { api, Measure, Stats, Unauthorized } from "@/lib/api";

/** Seçili döneme göre sayımlar. `error` doluysa sayfa hata gösterir; veri gelene kadar `s` ve `m` boştur. */
export function useStats() {
  const [days, setDays] = useState(30);
  const [s, setS] = useState<Stats | null>(null);
  const [m, setM] = useState<Measure | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    setS(null); setM(null);
    Promise.all([api<Stats>(`/api/stats?days=${days}`), api<Measure>(`/api/measure?days=${days}`)])
      .then(([a, b]) => { setS(a); setM(b); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("İstatistikler alınamadı."); });
  }, [days]);
  return { days, setDays, s, m, error };
}

export function PeriodTabs({ days, setDays }: { days: number; setDays: (d: number) => void }): ReactNode {
  return (
    <div className="tabs" role="group" aria-label="Dönem">
      {[7, 30, 90].map((d) => <button key={d} className={days === d ? "tab on" : "tab"} aria-pressed={days === d} onClick={() => setDays(d)}>Son {d} gün</button>)}
    </div>
  );
}

export const pct = (n: number, total: number) => (total ? `%${Math.round((n / total) * 100)}` : "-");
