"use client";

import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, ApiError, send, Unauthorized } from "@/lib/api";

type Topic = { id: string; question: string; answer: string; custom: boolean; hint: string };
type Sugg = { id: string; question: string; count: number };
type Learn = { days: number; total: number; suggestions: Sugg[]; missed: Sugg[]; unmatched: number; expired: number };
type View = { topics: Topic[]; max_answer: number; max_question: number };

export default function CompanyInfo() {
  const [view, setView] = useState<View | null>(null);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [learn, setLearn] = useState<Learn | null>(null);

  useEffect(() => {
    api<View>("/api/company-info").then((v) => { setView(v); setTopics(v.topics); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Firma bilgileri alınamadı."); });
  }, []);

  useEffect(() => { api<Learn>("/api/company-info/suggestions?days=30").then(setLearn).catch(() => setLearn(null)); }, []);

  if (!view) return error ? <Notice kind="error">{error}</Notice> : <Loading />;

  const answered = topics.filter((t) => t.answer.trim()).length;
  const edit = (i: number, patch: Partial<Topic>) => { setMessage(""); setTopics((cur) => cur.map((t, j) => (j === i ? { ...t, ...patch } : t))); };

  async function save() {
    setBusy(true); setError(""); setMessage("");
    try {
      const v = await send<View>("PUT", "/api/company-info", { topics: topics.map(({ id, question, answer }) => ({ id, question, answer })) });
      setView(v); setTopics(v.topics);
      setMessage("Kaydedildi. Asistan bir sonraki turda yeni cevapları kullanır.");
    } catch (e) {
      setError(e instanceof ApiError && e.detail ? e.detail : "Kaydedilemedi.");
    }
    setBusy(false);
  }

  return (
    <>
      <PageHead title="Firma bilgileri"
        lead="Müşteriler ürün dışında da sorar: ne iş yaptığınızı, adresinizi, saatlerinizi. Aşağıdaki soruların cevabını bir kez yazın; müşteri sorduğunda asistan yazdığınız metni aynen gönderir. Cevabını yazmadığınız soru cevaplanmaz, mail size düşer." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {learn && (learn.suggestions.length > 0 || learn.missed.length > 0) && (
        <Notice kind="info">
          {learn.suggestions.length > 0 && <>
            <strong>Son {learn.days} günde size kalan genel sorulardan şu konuların cevabı boş:</strong>
            <ul style={{ margin: "6px 0" }}>{learn.suggestions.map((x) => <li key={x.id}>{x.question} ({x.count} mail)</li>)}</ul>
            Cevabını yazarsanız asistan bu soruları kendisi cevaplar. Bu yalnız bir sayımdır; yazıp yazmamak size kalmış.
          </>}
          {learn.missed.length > 0 && <p style={{ margin: "8px 0 0" }}>
            Cevabı yazılı olduğu halde asistanın seçmeyip size bıraktığı konular: {learn.missed.map((x) => `${x.question} (${x.count})`).join(", ")}. Sorunun ifadesini müşterilerin yazdığı gibi sadeleştirmek yardımcı olabilir.
          </p>}
        </Notice>
      )}
      <p className="hint">{answered} / {topics.length} soru cevaplı. Asistan cevabı kendi yazmaz, yalnız hangi sorunun sorulduğunu seçer; bu yüzden ne yazarsanız o gider. Fiyat, indirim ya da söz niteliğinde bir şey yazmayın.</p>

      {topics.map((t, i) => (
        <div className="card" key={t.id || `new-${i}`} style={{ maxWidth: 720 }}>
          <div className="top" style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "baseline" }}>
            {t.custom ? (
              <input aria-label="Soru" value={t.question} maxLength={view.max_question} onChange={(e) => edit(i, { question: e.target.value })} style={{ fontWeight: 600 }} />
            ) : <h3 style={{ margin: 0 }}>{t.question}</h3>}
            <span className={`badge ${t.answer.trim() ? "ok" : ""}`}>{t.answer.trim() ? "Cevaplanıyor" : "Boş"}</span>
          </div>
          <div className="field" style={{ marginTop: 12 }}>
            <label htmlFor={`a-${i}`}>Cevap</label>
            <textarea id={`a-${i}`} rows={4} value={t.answer} maxLength={view.max_answer} onChange={(e) => edit(i, { answer: e.target.value })}
              placeholder={t.hint || "Müşteriye gidecek cevabı yazın."} />
            <p className="help">{t.answer.length} / {view.max_answer}</p>
          </div>
          {t.custom && <button type="button" className="btn small" onClick={() => setTopics((cur) => cur.filter((_, j) => j !== i))}>Bu soruyu sil</button>}
        </div>
      ))}

      <div className="actions" style={{ marginTop: 0 }}>
        <button type="button" className="btn" onClick={() => setTopics((cur) => [...cur, { id: "", question: "", answer: "", custom: true, hint: "" }])}>Soru ekle</button>
        <button type="button" className="primary" disabled={busy} onClick={save}>Kaydet</button>
      </div>
    </>
  );
}
