"use client";

import { ReactNode } from "react";
import { ModelEntry } from "@/lib/api";

export type Pick = { model: string; effort: string; provider?: string };
export type LiveModel = { id: string; label: string };

const TIERS: [ModelEntry["tier"], string, string][] = [
  ["hizli", "Hızlı ve ucuz", "ok"], ["dengeli", "Dengeli", "accent"], ["guclu", "Güçlü ve pahalı", "warn"],
];
const EFFORT_LABEL: Record<string, string> = { low: "Düşük", medium: "Orta", high: "Yüksek", xhigh: "Çok yüksek", max: "En yüksek" };

/** Bir görev için accordion: üstte seçili model özeti, açılınca modeller kartlar halinde, altında efor seçenekleri. */
export function ModelPicker({ id, title, what, open, onToggle, value, onChange, entries, live, fallback, isDefault, effortSupported, defaultLabel, serviceBox }: {
  id: string; title: string; what: string; open: boolean; onToggle: () => void;
  value: Pick; onChange: (v: Pick) => void; entries: ModelEntry[]; live: LiveModel[];
  /** Görevde model boşsa geçerli olan (varsayılan) seçim. */
  fallback: Pick; isDefault: boolean; effortSupported: boolean; defaultLabel: string;
  /** Görevin kendi servisini seçme kutusu (yalnız görev kartlarında). */
  serviceBox?: ReactNode;
}) {
  const modelId = value.model || fallback.model;
  const entry = entries.find((e) => e.id === modelId);
  const known = new Set(entries.map((e) => e.id));
  const extra = live.filter((m) => !known.has(m.id));
  const manual = Boolean(modelId) && !entry && !extra.some((m) => m.id === modelId);
  // Efor seçenekleri: kataloğun bildiği model için onun listesi; bilinmeyen modelde sağlayıcı destekliyorsa genel liste.
  const efforts = entry ? entry.efforts : effortSupported ? ["off", "low", "medium", "high"] : ["off"];
  const showEffort = efforts.length > 1;
  const effEff = value.effort || (isDefault ? "off" : fallback.effort);
  const offLabel = entry && !entry.can_disable_thinking ? "Modelin varsayılanı" : "Kapalı";
  const label = (e: string) => (e === "off" ? offLabel : EFFORT_LABEL[e] ?? e);
  const effortText = !showEffort ? "" : effEff === "off" ? (entry && !entry.can_disable_thinking ? "efor: varsayılan" : "düşünme kapalı") : `efor: ${label(effEff).toLowerCase()}`;
  const pick = (m: string) => onChange({ model: m, effort: showEffortFor(m) ? value.effort : "" });
  function showEffortFor(m: string) { const e = entries.find((x) => x.id === m); return e ? e.efforts.length > 1 : effortSupported; }

  return (
    <div className={`acc${open ? " open" : ""}`}>
      <button type="button" className="acc-head" aria-expanded={open} aria-controls={`${id}-body`} onClick={onToggle}>
        <span className="what"><strong>{title}</strong><span>{what}</span></span>
        <span className="now">
          <b>{value.model ? (entry?.label ?? value.model) : isDefault ? (entry?.label ?? modelId) : defaultLabel}</b>
          <span>{value.model || isDefault ? effortText : "varsayılanı kullanır"}</span>
        </span>
        <span className="chev" aria-hidden="true" />
      </button>
      {open && (
        <div className="acc-body" id={`${id}-body`} role="group" aria-label={`${title} için model`}>
          {serviceBox}
          {!isDefault && (
            <>
              <div className="mopts">
                <label className="mopt">
                  <input type="radio" name={`${id}-m`} checked={!value.model} onChange={() => onChange({ model: "", effort: "" })} />
                  <span className="row"><strong>Varsayılanı kullan</strong></span>
                  <span className="note">{defaultLabel}</span>
                </label>
              </div>
            </>
          )}
          {TIERS.map(([tier, title2, tone]) => {
            const list = entries.filter((e) => e.tier === tier);
            if (!list.length) return null;
            return (
              <div key={tier}>
                <div className="tier">{title2} <span className={`badge ${tone}`} style={{ marginLeft: 6 }}>{tier === "hizli" ? "$" : tier === "dengeli" ? "$$" : "$$$"}</span></div>
                <div className="mopts">
                  {list.map((e) => (
                    <label key={e.id} className="mopt">
                      <input type="radio" name={`${id}-m`} checked={value.model === e.id || (isDefault && !value.model && modelId === e.id)} onChange={() => pick(e.id)} />
                      <span className="row"><strong>{e.label}</strong>{e.price && <span className="price">{e.price}</span>}</span>
                      <span className="note">{e.note}{!e.verified && <> <span className="tag">· resmî sayfada bulunamadı</span></>}</span>
                    </label>
                  ))}
                </div>
              </div>
            );
          })}
          {extra.length > 0 && (
            <div>
              <div className="tier">Servisteki diğer modeller</div>
              <div className="mopts">
                {extra.map((m) => (
                  <label key={m.id} className="mopt">
                    <input type="radio" name={`${id}-m`} checked={value.model === m.id} onChange={() => pick(m.id)} />
                    <span className="row"><strong>{m.label}</strong></span>
                    <span className="note">{m.id}</span>
                  </label>
                ))}
              </div>
            </div>
          )}
          <details className="manual" open={manual}>
            <summary>Listede yok mu? Model adını kendiniz yazın</summary>
            <div className="field" style={{ marginTop: 8, maxWidth: 420 }}>
              <label htmlFor={`${id}-man`} className="sr-only">Model adı</label>
              <input id={`${id}-man`} value={manual ? value.model : ""} placeholder="servisin verdiği tam model adı" onChange={(e) => pick(e.target.value.trim())} />
            </div>
          </details>

          {showEffort && (
            <>
              <div className="tier">Düşünme eforu <span style={{ textTransform: "none", letterSpacing: 0, fontWeight: 400 }}>· yükseldikçe maliyet ve süre artar, bu işler için düşük yeterlidir</span></div>
              <div className="efforts" role="radiogroup" aria-label="Düşünme eforu">
                {!isDefault && (
                  <label><input type="radio" name={`${id}-e`} checked={!value.effort} onChange={() => onChange({ ...value, effort: "" })} />Varsayılanla aynı</label>
                )}
                {efforts.map((e) => (
                  <label key={e}><input type="radio" name={`${id}-e`} checked={value.effort === e || (isDefault && !value.effort && e === "off")} onChange={() => onChange({ ...value, effort: e })} />{label(e)}</label>
                ))}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
