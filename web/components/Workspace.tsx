"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { animate } from "motion";
import { api, DEMO, type Preview, type SessionState } from "@/lib/api";
import MappingCanvas from "./MappingCanvas";
import ReviewQueue, { orderMappings, type QueueFilter } from "./ReviewQueue";
import BottomTabs, { type TabId } from "./BottomTabs";

function fmtDuration(s: number) {
  if (s < 60) return `${Math.round(s)} s`;
  const m = Math.floor(s / 60);
  return `${m} min ${Math.round(s % 60)} s`;
}

function CountUp({ to, format }: { to: number; format: (n: number) => string }) {
  const ref = useRef<HTMLElement>(null);
  const from = useRef(0);
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce || !ref.current) {
      if (ref.current) ref.current.textContent = format(to);
      from.current = to;
      return;
    }
    const controls = animate(from.current, to, {
      duration: 0.9, ease: "easeOut",
      onUpdate: (v) => { if (ref.current) ref.current.textContent = format(v); },
    });
    from.current = to;
    return () => controls.stop();
  }, [to, format]);
  return <b ref={ref}>{format(0)}</b>;
}

type Modal = null | "summary" | "export" | "help" | "bulk";

export default function Workspace({ initial, onClose }: { initial: SessionState; onClose: () => void }) {
  const [state, setState] = useState(initial);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [focused, setFocused] = useState<string | null>(() => orderMappings(initial.mappings)[0]?.card ?? null);
  const [editing, setEditing] = useState<string | null>(null);
  const [fresh, setFresh] = useState<Set<string>>(new Set());
  const [tab, setTab] = useState<TabId>("data");
  const [modal, setModal] = useState<Modal>(null);
  const [filter, setFilter] = useState<QueueFilter>("all");
  const [threshold, setThreshold] = useState(80);
  const [csv, setCsv] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [reveal, setReveal] = useState(0);
  const sid = state.id;
  const shownSummary = useRef(false);

  // one orchestrated moment: columns snap into their fields as the engine's decisions are replayed
  useEffect(() => {
    const total = initial.mappings.length;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setReveal(total); return; }
    let i = 0;
    const t = window.setInterval(() => { i += 1; setReveal(i); if (i >= total) window.clearInterval(t); }, 110);
    return () => window.clearInterval(t);
  }, [initial.mappings.length]);
  const revealing = reveal < state.mappings.length;

  const say = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast((t) => (t === msg ? null : t)), 2600);
  }, []);

  useEffect(() => { api.preview(sid).then(setPreview).catch(() => {}); }, [sid, state]);

  const apply = useCallback(async (fn: () => Promise<SessionState>, msg?: string) => {
    setBusy(true);
    try {
      const next = await fn();
      setState(next);
      if (msg) say(msg);
      return next;
    } catch (e) {
      say((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [say]);

  const ordered = useMemo(() => orderMappings(state.mappings), [state.mappings]);
  const pending = state.mappings.filter((m) => m.status === "pending").length;

  // when the last waiting column is decided, show what the import achieved (once per session)
  useEffect(() => {
    if (pending === 0 && !shownSummary.current && state.audit.length > 0) {
      shownSummary.current = true;
      window.setTimeout(() => setModal("summary"), 650);
    }
  }, [pending, state.audit.length]);

  const nextPending = useCallback((after: string, list = ordered) => {
    const pend = list.filter((m) => m.status === "pending" && m.card !== after);
    return pend[0]?.card ?? after;
  }, [ordered]);

  const stampFresh = useCallback((card: string) => {
    setFresh((f) => new Set(f).add(card));
    window.setTimeout(() => setFresh((f) => { const n = new Set(f); n.delete(card); return n; }), 900);
  }, []);

  const decide = useCallback(async (card: string, action: "approve" | "reject" | "reset") => {
    if (action === "reset") { await apply(() => api.decide(sid, card, action)); return; }
    const status = action === "approve" ? "approved" : "rejected";
    stampFresh(card);
    setState((st) => ({ ...st, mappings: st.mappings.map((m) => (m.card === card ? { ...m, status, _hold: true } as typeof m : m)) }));
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const wait = new Promise((r) => window.setTimeout(r, reduce ? 0 : 520));
    const next = await apply(async () => { const [res] = await Promise.all([api.decide(sid, card, action), wait]); return res; });
    if (next) setFocused(nextPending(card, orderMappings(next.mappings)));
  }, [apply, sid, nextPending, stampFresh]);

  const edit = useCallback(async (card: string, targets: string[]) => {
    setEditing(null);
    const next = await apply(() => api.decide(sid, card, "edit", targets), targets.length ? `Mapped to ${targets[0].replace(/_/g, " ")}` : "Column left out");
    if (next) stampFresh(card);
  }, [apply, sid, stampFresh]);

  const undo = useCallback(() => apply(() => api.undo(sid), "Undone"), [apply, sid]);
  const approveAbove = useCallback((min: number) => {
    setModal(null);
    return apply(() => api.approveAll(sid, min), min > 0 ? `Approved everything at ${Math.round(min * 100)}% or higher` : "Approved everything waiting");
  }, [apply, sid]);
  const remember = useCallback(async () => {
    try {
      const r = await api.remember(sid);
      say(`Saved ${r.remembered} decision(s) for ${r.customer ?? "this customer"}`);
    } catch (e) { say((e as Error).message); }
  }, [sid, say]);
  const openExport = useCallback(async () => {
    setModal("export");
    setCsv(null);
    try { setCsv(await api.csvText(sid)); } catch { setCsv(""); }
  }, [sid]);
  const copyCsv = useCallback(async () => {
    try { await navigator.clipboard.writeText(csv ?? ""); say("Copied the clean CSV"); }
    catch { say("Your browser blocked copying. Select the text and copy it instead."); }
  }, [csv, say]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA" || t.isContentEditable) return;
      if (e.key === "Escape") { setModal(null); setEditing(null); return; }
      if (modal) return;
      if (e.metaKey || e.ctrlKey) {
        if (e.key.toLowerCase() === "z") { e.preventDefault(); undo(); }
        return;
      }
      const idx = ordered.findIndex((m) => m.card === focused);
      const k = e.key;
      if (k === "j" || k === "ArrowDown") { e.preventDefault(); setFocused(ordered[Math.min(idx + 1, ordered.length - 1)]?.card ?? null); }
      else if (k === "k" || k === "ArrowUp") { e.preventDefault(); setFocused(ordered[Math.max(idx - 1, 0)]?.card ?? null); }
      else if (k === "a" && focused) decide(focused, "approve");
      else if (k === "r" && focused) decide(focused, "reject");
      else if (k === "e" && focused) { e.preventDefault(); setEditing(focused); }
      else if (k === "u") undo();
      else if (k === "A") approveAbove(0);
      else if (k === "?") setModal("help");
      else if (k === "s") setModal("summary");
      else if (k === "1") setTab("data");
      else if (k === "2") setTab("fixes");
      else if (k === "3") setTab("log");
      else if (k === "4") setTab("audit");
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [ordered, focused, decide, undo, approveAbove, modal]);

  const r = state.summary.routes;
  const total = Math.max(1, r.auto + r.review + r.manual);
  const q = state.quality;
  const fmtPct = useCallback((n: number) => `${n.toFixed(1)}%`, []);
  const cellsFixed = state.fix_cards.filter((c) => c.kind === "transform").reduce((s, c) => s + (c.affected_rows ?? 0), 0);
  const flagged = state.fix_cards.filter((c) => c.kind === "validation").reduce((s, c) => s + (c.affected_rows ?? 0), 0);
  const layoutFixes = state.cards.filter((c) => c.kind === "structure").length;
  const byYou = state.mappings.filter((m) => m.status === "approved" || m.status === "rejected").length;
  const autoN = state.mappings.filter((m) => m.status === "auto").length;
  const aboveThreshold = state.mappings.filter((m) => m.status === "pending" && m.probability * 100 >= threshold).length;
  const steps: [string, "done" | "now" | "next", string][] = [
    ["Read the file", "done", `${state.summary.table.rows.toLocaleString("en-IN")} rows, header on row ${state.summary.table.header_row}`],
    ["Map columns", revealing ? "now" : "done", revealing ? "Matching…" : `${state.mappings.filter((m) => m.targets.length).length} of ${state.mappings.length} mapped`],
    ["Review", revealing ? "next" : pending ? "now" : "done", pending ? `${pending} waiting for you` : "All reviewed"],
    ["Export", pending || revealing ? "next" : "now", "CSV, dbt, data contract"],
  ];

  return (
    <div className="shell">
      {busy && <div className="busy" aria-hidden />}
      <header className="topbar">
        <div style={{ display: "flex", gap: "0.9rem", alignItems: "center", minWidth: 0 }}>
          <button className="btn btn-quiet" onClick={onClose} aria-label="Back to start" title="Back to start">
            <span className="wordmark-seal" aria-hidden>IQ</span>
          </button>
          <div className="file-title">
            <strong title={state.summary.file}>{state.summary.file}</strong>
            <span>
              into {state.schema.name.replace(/_/g, " ")}
              {state.source.tables.length > 1 && !DEMO && (
                <>
                  {", "}
                  <select
                    aria-label="Choose table"
                    style={{ background: "transparent", border: 0, color: "var(--ink-dim)" }}
                    value={state.source.tables.findIndex((t) => t.name === state.summary.table.name)}
                    onChange={(e) => apply(() => api.selectTable(sid, Number(e.target.value)), "Switched table")}
                  >
                    {state.source.tables.map((t, i) => <option key={t.name} value={i}>{t.name} ({t.rows}×{t.cols})</option>)}
                  </select>
                </>
              )}
            </span>
          </div>
        </div>
        <div className="meters">
          <div className="meter">
            <small>Columns</small>
            <div className="route-bar" aria-label={`${r.auto} auto, ${r.review} review, ${r.manual} need you`}>
              <i style={{ width: `${(100 * r.auto) / total}%`, background: "var(--auto)" }} />
              <i style={{ width: `${(100 * r.review) / total}%`, background: "var(--review)" }} />
              <i style={{ width: `${(100 * r.manual) / total}%`, background: "var(--manual)" }} />
            </div>
            <small>{r.auto} automatic, {r.review + r.manual} to check</small>
          </div>
          <div className="meter"><small>Required fields</small><b>{q.required_covered} of {q.required_total}</b></div>
          <div className="meter"><small>Valid cells</small><CountUp to={q.valid_cells * 100} format={fmtPct} /></div>
          <div className="meter" title={state.time.basis}>
            <small>By hand vs here (estimate)</small>
            <b><span className="struck">{fmtDuration(state.time.manual_seconds)}</span> <span style={{ color: "var(--auto)" }}>{fmtDuration(state.time.assisted_seconds)}</span></b>
          </div>
        </div>
        <div className="actions">
          <button className="btn btn-quiet" onClick={undo} disabled={!state.can_undo} title="Undo (U)">Undo</button>
          <button className="btn btn-quiet" onClick={() => setModal("summary")} title="Summary (S)">Summary</button>
          <button className="btn btn-stamp" onClick={openExport}>Export</button>
        </div>
      </header>

      <ol className="steps" aria-label="Progress">
        {steps.map(([label, st, note], i) => (
          <li key={label} className={`step ${st}`}>
            <span className="step-dot" aria-hidden>{st === "done" ? "✓" : i + 1}</span>
            <span><b>{label}</b><small>{note}</small></span>
          </li>
        ))}
      </ol>

      <div className="panes">
        <aside className="pane" aria-label="Source columns">
          <div className="pane-head"><h2>Their columns</h2><span>{state.profiles.length}</span></div>
          {state.profiles.map((p) => {
            const m = state.mappings.find((x) => x.index === p.index);
            const strong = Object.entries(p.patterns).filter(([k, v]) => v >= 0.8 && !["number", "amount", "money"].includes(k));
            return (
              <div key={p.index} className={`col-item ${m?.card === focused ? "active" : ""}`} onClick={() => m && setFocused(m.card)}>
                <span className="name">{p.name}<em>{p.null_rate > 0 ? `${Math.round(p.null_rate * 100)}% empty` : ""}</em></span>
                <span className="samples">{p.samples.slice(0, 3).join(", ")}</span>
                <span className="badges">
                  {m && <span className="badge" style={{ color: m.targets.length ? "var(--ink-text)" : "var(--ink-faint)" }}>
                    {m.targets.length ? `to ${m.targets.map((t) => t.replace(/_/g, " ")).join(" + ")}` : "left out"}
                  </span>}
                  {strong.slice(0, 2).map(([k, v]) => (
                    <span className="badge strong" key={k}>{{ phone_in: "phone", number_unit: "qty + unit", in_state: "state", in_city: "city", sequence: "row counter" }[k] ?? k} {Math.round(v * 100)}%</span>
                  ))}
                </span>
              </div>
            );
          })}
        </aside>

        <section className="pane" aria-label="Mapping canvas" style={{ overflow: "hidden" }}>
          <MappingCanvas state={state} focusedCard={focused} onFocus={setFocused} reveal={reveal} />
        </section>

        <aside className="pane" aria-label="Review queue">
          <div className="pane-head">
            <h2>Review</h2>
            {pending > 0 && <button className="btn btn-quiet small" onClick={() => setModal("bulk")}>Approve many</button>}
          </div>
          <div className="chips" role="radiogroup" aria-label="Filter">
            {([["all", "All"], ["waiting", `Waiting ${pending}`], ["auto", `Automatic ${autoN}`], ["decided", `Decided ${byYou}`]] as [QueueFilter, string][]).map(([id, label]) => (
              <button key={id} role="radio" aria-checked={filter === id} className="chip" onClick={() => setFilter(id)}>{label}</button>
            ))}
          </div>
          <ReviewQueue
            mappings={state.mappings}
            fields={state.schema.fields}
            focused={focused}
            editing={editing}
            freshStamps={fresh}
            filter={filter}
            onFocus={setFocused}
            onDecide={decide}
            onEdit={edit}
            setEditing={setEditing}
          />
        </aside>
      </div>

      <BottomTabs state={state} preview={preview} tab={tab} setTab={setTab} demo={DEMO} />

      {toast && <div className="toast" role="status">{toast}</div>}

      {modal && (
        <div className="help" onClick={() => setModal(null)}>
          <div className={`help-card ${modal === "summary" || modal === "export" ? "wide" : ""}`} role="dialog" aria-modal="true" onClick={(e) => e.stopPropagation()}>
            {modal === "help" && (
              <>
                <h2 style={{ fontSize: "var(--step-1)" }}>Keyboard</h2>
                <dl>
                  <dt><kbd>J</kbd> <kbd>K</kbd></dt><dd>Next / previous column</dd>
                  <dt><kbd>A</kbd></dt><dd>Approve the mapping</dd>
                  <dt><kbd>R</kbd></dt><dd>Reject it</dd>
                  <dt><kbd>E</kbd></dt><dd>Change the target field</dd>
                  <dt><kbd>Shift</kbd> <kbd>A</kbd></dt><dd>Approve everything waiting</dd>
                  <dt><kbd>U</kbd></dt><dd>Undo</dd>
                  <dt><kbd>S</kbd></dt><dd>Summary</dd>
                  <dt><kbd>1</kbd>–<kbd>4</kbd></dt><dd>Data, fixes, agent log, decisions</dd>
                </dl>
              </>
            )}

            {modal === "bulk" && (
              <>
                <h2 style={{ fontSize: "var(--step-1)" }}>Approve the confident ones</h2>
                <p className="muted">Approve every waiting column the engine is at least this sure about. You can undo it.</p>
                <label className="slider">
                  <input type="range" min={50} max={100} step={1} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} aria-label="Minimum confidence" />
                  <b>{threshold}%</b>
                </label>
                <p className="muted">{aboveThreshold} of {pending} waiting column(s) qualify.</p>
                <div className="row-actions">
                  <button className="btn btn-stamp" disabled={!aboveThreshold} onClick={() => approveAbove(threshold / 100)}>Approve {aboveThreshold}</button>
                  <button className="btn" onClick={() => approveAbove(0)}>Approve all {pending}</button>
                </div>
              </>
            )}

            {modal === "summary" && (
              <>
                <h2 style={{ fontSize: "var(--step-2)" }}>{pending ? "Where this import stands" : "Ready to export"}</h2>
                <p className="muted">{state.summary.file} into {state.schema.name.replace(/_/g, " ")}</p>
                <div className="results">
                  <div><b>{state.summary.table.rows.toLocaleString("en-IN")}</b><span>clean rows</span></div>
                  <div><b>{cellsFixed.toLocaleString("en-IN")}</b><span>cells reformatted (dates, amounts, units)</span></div>
                  <div><b>{layoutFixes}</b><span>layout fixes (titles, totals, headers)</span></div>
                  <div><b>{autoN}</b><span>columns mapped automatically</span></div>
                  <div><b>{byYou}</b><span>columns you decided</span></div>
                  <div><b className={flagged ? "warn" : ""}>{flagged}</b><span>values that failed a check</span></div>
                </div>
                <div className="before-after">
                  <span>By hand, about <b className="struck">{fmtDuration(state.time.manual_seconds)}</b></span>
                  <span>With OnboardIQ, about <b style={{ color: "var(--auto)" }}>{fmtDuration(state.time.assisted_seconds)}</b></span>
                  <small>{state.time.basis}</small>
                </div>
                {state.summary.missing_required.length > 0 && (
                  <p className="error-note">No column yet for required field(s): {state.summary.missing_required.join(", ")}</p>
                )}
                <div className="row-actions">
                  <button className="btn btn-stamp" onClick={openExport}>Export</button>
                  {pending > 0 && <button className="btn" onClick={() => setModal(null)}>Keep reviewing</button>}
                  <button className="btn btn-quiet" onClick={() => { setModal(null); remember(); }}>Remember for this customer</button>
                </div>
              </>
            )}

            {modal === "export" && (
              <>
                <h2 style={{ fontSize: "var(--step-2)" }}>Export</h2>
                {!DEMO ? (
                  <div className="export-grid">
                    <a className="export-opt" href={api.exportUrl(sid, "csv")}><b>Clean CSV</b><span>Typed values, one column per field</span></a>
                    <a className="export-opt" href={api.exportUrl(sid, "parquet")}><b>Parquet</b><span>For warehouses, pandas and polars</span></a>
                    <a className="export-opt" href={api.exportUrl(sid, "dbt")}><b>dbt project + data contract</b><span>Seed, staging model, tests and column lineage</span></a>
                  </div>
                ) : (
                  <>
                    <div className="export-grid">
                      <a className="export-opt" href={api.exportUrl(sid, "csv")} download><b>Clean CSV</b><span>Typed values, one column per field</span></a>
                      <a className="export-opt" href={api.exportUrl(sid, "dbt")} download><b>dbt project + data contract</b><span>Seed, staging model, tests and column lineage</span></a>
                    </div>
                    <p className="muted">These are the engine&apos;s results for this sample file. If your browser blocks the download, copy the CSV below.</p>
                  </>
                )}
                <div className="csv-head">
                  <span>Clean CSV{csv ? `: ${csv.trim().split("\n").length - 1} rows` : ""}</span>
                  <button className="btn" onClick={copyCsv} disabled={!csv}>Copy CSV</button>
                </div>
                <pre className="csv">{csv === null ? "Loading…" : csv.split("\n").slice(0, 30).join("\n") + (csv.split("\n").length > 30 ? "\n…" : "")}</pre>
                <div className="row-actions">
                  <button className="btn btn-quiet" onClick={() => { setModal(null); remember(); }}>Remember for this customer</button>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
