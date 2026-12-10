"use client";

import { useEffect, useState } from "react";
import { api, type Preview, type SessionState, type TraceEvent } from "@/lib/api";

function DiffGrid({ preview, state }: { preview: Preview | null; state: SessionState }) {
  if (!preview) return <p style={{ padding: "1rem", color: "#5a6178" }}>Building the clean preview…</p>;
  const types = Object.fromEntries(state.schema.fields.map((f) => [f.name, f.type]));
  const cols = preview.columns.filter((c) => preview.rows.some((r) => r[c]?.v !== null));
  const empty = preview.columns.filter((c) => !cols.includes(c));
  return (
    <div className="grid-paper">
      <div className="grid-legend">
        <span><i style={{ background: "rgba(106,90,224,0.25)" }} />changed by a fix (original shown struck through)</span>
        <span><i style={{ background: "rgba(214,71,60,0.3)" }} />failed a check or couldn&apos;t be parsed</span>
        <span>Showing {preview.rows.length} of {preview.total_rows.toLocaleString("en-IN")} rows</span>
        {empty.length > 0 && <span>No column yet for: {empty.map((c) => c.replace(/_/g, " ")).join(", ")}</span>}
      </div>
      <table className="dgrid">
        <thead>
          <tr>
            <th aria-label="Row" />
            {cols.map((c) => (
              <th key={c}>{c.replace(/_/g, " ")}<small>{types[c]}</small></th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((r, i) => (
            <tr key={i}>
              <td className="rowno">{i + 1}</td>
              {cols.map((c) => {
                const cell = r[c];
                const cls = cell.invalid ? "invalid" : cell.changed ? "changed" : cell.v === null ? "null" : "";
                return (
                  <td key={c} className={cls} title={cell.raw && cell.raw !== cell.v ? `original: ${cell.raw}` : undefined}>
                    {cell.v ?? "–"}
                    {cell.changed && cell.raw && <span className="raw">{cell.raw}</span>}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AgentLog({ sessionId, fallback }: { sessionId: string; fallback: TraceEvent[] }) {
  const [events, setEvents] = useState<TraceEvent[]>([]);
  const [done, setDone] = useState(false);
  useEffect(() => {
    setEvents([]);
    setDone(false);
    let es: EventSource | null = null;
    const url = api.eventsUrl(sessionId);
    if (!url) {
      const timers = fallback.map((ev, i) => window.setTimeout(() => {
        setEvents((prev) => [...prev, ev]);
        if (i === fallback.length - 1) setDone(true);
      }, 140 * (i + 1)));
      if (!fallback.length) setDone(true);
      return () => timers.forEach(clearTimeout);
    }
    try {
      es = new EventSource(url);
      es.onmessage = (m) => setEvents((prev) => [...prev, JSON.parse(m.data)]);
      es.addEventListener("done", () => { setDone(true); es?.close(); });
      es.onerror = () => { es?.close(); setEvents(fallback); setDone(true); };
    } catch {
      setEvents(fallback);
      setDone(true);
    }
    return () => es?.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);
  return (
    <ol className="log" aria-live="polite">
      {events.map((e, i) => (
        <li key={i} className={`lv-${e.level}`}>
          <span className="stage">{e.stage}</span>
          <span className="msg">{e.message}</span>
          <span className="ms">{e.ms != null ? `${e.ms.toFixed(0)} ms` : ""}</span>
        </li>
      ))}
      {!done && <li><span /><span><span className="cursor" /></span><span /></li>}
    </ol>
  );
}

function Fixes({ state }: { state: SessionState }) {
  const all = [...state.cards.filter((c) => c.kind === "structure"), ...state.fix_cards];
  if (!all.length) return <p style={{ padding: "1rem", color: "var(--ink-dim)" }}>No fixes needed.</p>;
  const label = { structure: "Layout", transform: "Format", validation: "Check", mapping: "Mapping" };
  return (
    <div className="fixes">
      {all.map((c) => (
        <div className="fix" key={c.id}>
          <span className="k">{label[c.kind]}</span>
          <div>
            <div>{c.title}{c.detail ? <span style={{ color: "var(--ink-dim)" }}> {c.detail}</span> : null}</div>
            {(c.before.length > 0 || c.after.length > 0) && (
              <div className="ba">
                {c.before.slice(0, 4).map((b, i) => (
                  <span key={i}><s>{b}</s>{c.after[i] ? ` becomes ${c.after[i]}` : ""}</span>
                ))}
              </div>
            )}
          </div>
        </div>
      ))}
    </div>
  );
}

function Audit({ state }: { state: SessionState }) {
  if (!state.audit.length) return <p style={{ padding: "1rem", color: "var(--ink-dim)" }}>Your decisions will be recorded here, with the time and what changed.</p>;
  const verbs: Record<string, string> = { approve: "Approved", reject: "Rejected", reset: "Reopened", edit: "Changed", undo: "Undid the last decision", approve_all: "Approved everything waiting", select_table: "Switched table", remember: "Saved decisions for this customer" };
  return (
    <ol className="log">
      {[...state.audit].reverse().map((a, i) => (
        <li key={i}>
          <span className="stage">{new Date(a.ts * 1000).toLocaleTimeString()}</span>
          <span className="msg">{verbs[a.action] ?? a.action}{a.title ? `: ${a.title}` : ""}{a.count != null ? ` (${a.count})` : ""}</span>
          <span className="ms">{a.actor ?? ""}</span>
        </li>
      ))}
    </ol>
  );
}

export type TabId = "data" | "log" | "fixes" | "audit";

export default function BottomTabs({ state, preview, tab, setTab, demo = false }: {
  state: SessionState; preview: Preview | null; tab: TabId; setTab: (t: TabId) => void; demo?: boolean;
}) {
  const tabs: [TabId, string][] = [
    ["data", "Clean data"],
    ["fixes", `Fixes (${state.cards.filter((c) => c.kind === "structure").length + state.fix_cards.length})`],
    ["log", "Agent log"],
    ["audit", `Decisions (${state.audit.length})`],
  ];
  return (
    <section className="bottom">
      <div className="tabs" role="tablist">
        {tabs.map(([id, label]) => (
          <button key={id} role="tab" className="tab" aria-selected={tab === id} onClick={() => setTab(id)}>{label}</button>
        ))}
        <span className="tab-spacer" />
        <span className="tab-note">
          {demo && tab === "data" ? "Demo: the data preview and exports show the engine's original proposal. " : ""}
          Press <kbd>?</kbd> for shortcuts
        </span>
      </div>
      <div className="tab-body" role="tabpanel">
        {tab === "data" && <DiffGrid preview={preview} state={state} />}
        {tab === "log" && <AgentLog sessionId={state.id} fallback={state.trace} />}
        {tab === "fixes" && <Fixes state={state} />}
        {tab === "audit" && <Audit state={state} />}
      </div>
    </section>
  );
}
