"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";
import type { Field, MappingView } from "@/lib/api";
import { ROUTE_COLOR } from "./MappingCanvas";

export type QueueFilter = "all" | "waiting" | "auto" | "decided";

export function orderMappings(ms: MappingView[]): MappingView[] {
  // a card being stamped keeps its place until the server confirms
  const rank = (m: MappingView) =>
    (m as MappingView & { _hold?: boolean })._hold ? (m.route === "manual" ? 0 : 1)
      : m.status === "pending" ? (m.route === "manual" ? 0 : 1) : m.status === "auto" ? 2 : 3;
  return [...ms].sort((a, b) => rank(a) - rank(b) || a.probability - b.probability);
}

function Stamp({ kind, fresh }: { kind: "approved" | "rejected"; fresh: boolean }) {
  const reduce = useReducedMotion();
  const label = kind === "approved" ? "Approved" : "Rejected";
  if (!fresh || reduce) {
    return <span className={`stamp-mark ${kind}`} style={{ transform: "rotate(-8deg)", opacity: 0.85 }}>{label}</span>;
  }
  return (
    <motion.span
      className={`stamp-mark ${kind}`}
      initial={{ scale: 2.2, rotate: -18, opacity: 0 }}
      animate={{ scale: 1, rotate: -8, opacity: 0.9 }}
      transition={{ type: "spring", stiffness: 520, damping: 22, mass: 0.7 }}
    >
      {label}
    </motion.span>
  );
}

function FieldPicker({ fields, current, onPick, onClose }: {
  fields: Field[]; current: string[]; onPick: (targets: string[]) => void; onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const [sel, setSel] = useState(0);
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => ref.current?.focus(), []);
  const options = useMemo(() => {
    const all = [...fields.map((f) => ({ name: f.name, hint: f.type })), { name: "__none__", hint: "leave this column out" }];
    const needle = q.toLowerCase().replace(/\s+/g, "_");
    return all.filter((o) => !needle || o.name.includes(needle) || (o.name === "__none__" && "ignore".includes(q.toLowerCase())));
  }, [fields, q]);
  const choose = (name: string) => onPick(name === "__none__" ? [] : [name]);
  return (
    <div className="picker" onClick={(e) => e.stopPropagation()}>
      <input
        ref={ref}
        value={q}
        aria-label="Search target fields"
        placeholder="Type a field name"
        onChange={(e) => { setQ(e.target.value); setSel(0); }}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Escape") onClose();
          if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, options.length - 1)); }
          if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
          if (e.key === "Enter" && options[sel]) choose(options[sel].name);
        }}
      />
      <ul role="listbox">
        {options.map((o, i) => (
          <li key={o.name}>
            <button type="button" role="option" aria-selected={i === sel} onClick={() => choose(o.name)}>
              <span>{o.name === "__none__" ? "Ignore this column" : o.name.replace(/_/g, " ")}{current.includes(o.name) ? " (current)" : ""}</span>
              <small>{o.hint}</small>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function ReviewQueue({ mappings, fields, focused, editing, freshStamps, filter = "all", onFocus, onDecide, onEdit, setEditing }: {
  mappings: MappingView[];
  filter?: QueueFilter;
  fields: Field[];
  focused: string | null;
  editing: string | null;
  freshStamps: Set<string>;
  onFocus: (card: string) => void;
  onDecide: (card: string, action: "approve" | "reject" | "reset") => void;
  onEdit: (card: string, targets: string[]) => void;
  setEditing: (card: string | null) => void;
}) {
  const held = (m: MappingView) => (m as MappingView & { _hold?: boolean })._hold;
  const keep = (m: MappingView) =>
    filter === "all" || held(m) ||
    (filter === "waiting" && m.status === "pending") ||
    (filter === "auto" && m.status === "auto") ||
    (filter === "decided" && (m.status === "approved" || m.status === "rejected"));
  const ordered = orderMappings(mappings).filter(keep);
  const refs = useRef<Record<string, HTMLDivElement | null>>({});
  useEffect(() => {
    if (focused) refs.current[focused]?.scrollIntoView({ block: "nearest" });
  }, [focused]);

  let lastGroup = "";
  const groupOf = (m: MappingView) =>
    (m as MappingView & { _hold?: boolean })._hold || m.status === "pending" ? "Waiting for you"
      : m.status === "auto" ? "Applied automatically" : "Decided";

  return (
    <div className="queue">
      {ordered.length === 0 && (
        <p className="muted" style={{ padding: "0.5rem 0.1rem" }}>
          {filter === "waiting" ? "Nothing is waiting for you. Open the summary to export." : "No columns in this view."}
        </p>
      )}
        {ordered.map((m) => {
          const g = groupOf(m);
          const header = g !== lastGroup ? <div className="queue-group" key={`g-${g}`}>{g}</div> : null;
          lastGroup = g;
          const isFocused = m.card === focused;
          const done = m.status === "approved" || m.status === "rejected";
          const target = m.targets.map((t) => t.replace(/_/g, " ")).join(" + ");
          return (
            <div key={m.card}>
              {header}
              <div
                ref={(el) => { refs.current[m.card] = el; }}
                className={`rcard ${isFocused ? "focused" : ""} ${done ? "done" : ""}`}
                onClick={() => onFocus(m.card)}
                aria-current={isFocused}
              >
                <i className="route-tick" style={{ background: done ? (m.status === "approved" ? "var(--stamp)" : "var(--manual)") : ROUTE_COLOR[m.route] }} />
                <span className="title">
                  {m.source}{" "}
                  <span style={{ color: "var(--ink-faint)", fontWeight: 400 }}>{m.targets.length ? "to" : "is left out"}</span>{" "}
                  {target}
                </span>
                <span className="conf" style={{ color: ROUTE_COLOR[m.route] }}>{Math.round(m.probability * 100)}%</span>
                <p className="why">{m.reason}{m.origin === "memory" ? " (remembered)" : m.origin === "llm" ? " (LLM)" : m.origin === "human" ? " (you)" : ""}</p>
                {isFocused && (
                  <>
                    <div className="evidence" aria-label="Evidence">
                      {(["lexical", "semantic", "value"] as const).map((k) => (
                        <div key={k} style={{ display: "contents" }}>
                          <span>{k === "lexical" ? "Header" : k === "semantic" ? "Meaning" : "Values"}</span>
                          <span className="bar"><i style={{ width: `${Math.round(m.evidence[k] * 100)}%` }} /></span>
                          <span>{m.evidence[k].toFixed(2)}</span>
                        </div>
                      ))}
                    </div>
                    {m.candidates.length > 1 && (
                      <div className="alts">
                        <span style={{ fontSize: "0.75rem", color: "var(--ink-faint)" }}>Other options:</span>
                        {m.candidates.filter(([t]) => !m.targets.includes(t)).slice(0, 3).map(([t, s]) => (
                          <button key={t} onClick={(e) => { e.stopPropagation(); onEdit(m.card, [t]); }}>
                            {t.replace(/_/g, " ")} {s.toFixed(2)}
                          </button>
                        ))}
                      </div>
                    )}
                    {editing === m.card ? (
                      <FieldPicker fields={fields} current={m.targets} onPick={(t) => onEdit(m.card, t)} onClose={() => setEditing(null)} />
                    ) : (
                      <div className="row-actions">
                        <button className="btn btn-stamp" onClick={(e) => { e.stopPropagation(); onDecide(m.card, "approve"); }}>Approve <kbd>A</kbd></button>
                        <button className="btn" onClick={(e) => { e.stopPropagation(); onDecide(m.card, "reject"); }}>Reject <kbd>R</kbd></button>
                        <button className="btn" onClick={(e) => { e.stopPropagation(); setEditing(m.card); }}>Change <kbd>E</kbd></button>
                        {done && <button className="btn btn-quiet" onClick={(e) => { e.stopPropagation(); onDecide(m.card, "reset"); }}>Reopen</button>}
                      </div>
                    )}
                  </>
                )}
                {done && <Stamp kind={m.status as "approved" | "rejected"} fresh={freshStamps.has(m.card)} />}
              </div>
            </div>
          );
        })}
    </div>
  );
}
