"use client";

import { useEffect, useRef, useState } from "react";
import { api, DEMO, type Demo, type SchemaInfo, type SessionState } from "@/lib/api";

const DEMO_COPY: Record<string, { title: string; note: string }> = {
  "stone-export": { title: "Shree Stone export register", note: "Title rows, totals row, footer notes, mixed date formats" },
  "grouped-header-export": { title: "Export register with grouped headers", note: "Two-row header, a blank gap, quantity unit hidden in the header" },
  "marble-gst": { title: "Rajasthan Marble Traders GST sales register", note: "CSV from Tally, GSTIN checksums, lakh-formatted amounts" },
  "crm-contacts": { title: "CRM contacts export", note: "One full-name column to split, phones in four formats" },
};

export default function Landing({ onStart }: { onStart: (s: SessionState) => void }) {
  const [schemas, setSchemas] = useState<SchemaInfo[]>([]);
  const [demos, setDemos] = useState<Demo[]>([]);
  const [schema, setSchema] = useState("export_manifest");
  const [customer, setCustomer] = useState("");
  const [llmKey, setLlmKey] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const [view, setView] = useState<"messy" | "clean">("messy");
  const touched = useRef(false);
  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const t = window.setTimeout(() => { if (!touched.current) setView("clean"); }, 2600);
    return () => window.clearTimeout(t);
  }, []);

  useEffect(() => {
    api.schemas().then(setSchemas).catch((e) => setError(`Can't reach the OnboardIQ API: ${e.message}. Start it with "onboardiq serve".`));
    api.demos().then(setDemos).catch(() => {});
  }, []);

  async function run(label: string, fn: () => Promise<SessionState>) {
    setBusy(label);
    setError(null);
    try {
      onStart(await fn());
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <main className="landing">
      {busy && <div className="busy" aria-hidden />}
      <section className="landing-copy">
        <div className="wordmark">
          <span className="wordmark-seal" aria-hidden>IQ</span> OnboardIQ
        </div>
        <h1>Bring the messy file.</h1>
        <p className="lede">
          OnboardIQ finds the real table, maps every column to your schema, and shows you each fix before it
          happens. You approve with one key. Next time this customer sends a file, it already knows.
        </p>

        <form
          className={`drop ${over ? "over" : ""}`}
          onDragOver={(e) => { e.preventDefault(); setOver(true); }}
          onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]); }}
          onSubmit={(e) => { e.preventDefault(); if (file) run("upload", () => api.upload(file, schema, customer, llmKey)); }}
        >
          <div>
            <strong>{file ? file.name : "Drop a CSV or Excel file here"}</strong>
            <div style={{ color: "var(--ink-dim)", fontSize: "var(--step--1)" }}>
              {file ? `${(file.size / 1024).toFixed(0)} KB` : "or "}
              {!file && (
                <button type="button" className="btn-quiet btn" style={{ padding: "0 0.25rem" }} onClick={() => input.current?.click()}>
                  choose a file
                </button>
              )}
            </div>
            <input ref={input} type="file" accept=".csv,.xlsx,.xlsm,.tsv,.txt" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </div>
          <div className="drop-row">
            <label className="field">
              Import into
              <select value={schema} onChange={(e) => setSchema(e.target.value)}>
                {(schemas.length ? schemas : [{ name: "export_manifest" } as SchemaInfo]).map((s) => (
                  <option key={s.name} value={s.name}>{s.name.replace(/_/g, " ")}</option>
                ))}
              </select>
            </label>
            <label className="field">
              Customer (for memory)
              <input value={customer} onChange={(e) => setCustomer(e.target.value)} placeholder="e.g. shree-stone" />
            </label>
            {!DEMO && <label className="field">
              Groq key (optional)
              <input value={llmKey} onChange={(e) => setLlmKey(e.target.value)} type="password" placeholder="used once, never stored" />
            </label>}
            <button className="btn btn-stamp" disabled={!file || !!busy}>{busy === "upload" ? "Reading…" : "Map this file"}</button>
          </div>
        </form>

        {DEMO && (
          <p style={{ margin: 0, color: "var(--ink-dim)", fontSize: "var(--step--1)", maxWidth: "36rem" }}>
            This is the static demo: the sample files below run on real OnboardIQ output and your review decisions
            work in the browser. To import your own file, run it locally with <code>onboardiq serve</code>.
          </p>
        )}
        {error && <p className="error-note" role="alert">{error}</p>}

        <div>
          <h2 style={{ fontSize: "var(--step-0)", marginBottom: "0.5rem" }}>Or open a sample file</h2>
          <div className="demo-list">
            {demos.map((d) => (
              <button key={d.id} className="demo-item" disabled={!!busy} onClick={() => run(d.id, () => api.startDemo(d.id))}>
                <div>
                  <strong>{DEMO_COPY[d.id]?.title ?? d.file}</strong>
                  <br />
                  <span>{DEMO_COPY[d.id]?.note}</span>
                </div>
                <span>{busy === d.id ? "Opening…" : d.schema.replace(/_/g, " ")}</span>
              </button>
            ))}
          </div>
        </div>
      </section>

      <aside className="landing-sheet" aria-label="Example: a messy export register and the clean result">
        <div className="ba-toggle" role="group" aria-label="Show the file before or after OnboardIQ">
          <button aria-pressed={view === "messy"} onClick={() => { touched.current = true; setView("messy"); }}>What customers send</button>
          <button aria-pressed={view === "clean"} onClick={() => { touched.current = true; setView("clean"); }}>What you get</button>
        </div>
        {view === "messy" ? (
          <table className="mini-sheet">
            <tbody>
              <tr><td className="t" colSpan={6}>SHREE STONE EXPORTS</td></tr>
              <tr><td className="t" colSpan={6}>Export Register FY 2026-27</td></tr>
              <tr><td className="h">Sr No</td><td className="h">Inv#</td><td className="h">Tarikh</td><td className="h">Consignee</td><td className="h">Qty</td><td className="h">Amt (Rs)</td></tr>
              <tr><td>1</td><td>SSE/EXP/001</td><td>05/04/2026</td><td>Gulf Stone Trading FZE</td><td>25.5 MT</td><td>₹4,59,000.00</td></tr>
              <tr><td>2</td><td>SSE/EXP/002</td><td>17-Apr-2026</td><td>Marmo Italia SRL</td><td>40 MT</td><td>7.2 Lakh</td></tr>
              <tr><td>3</td><td>SSE/EXP/003</td><td>2026-04-30</td><td>Pacific Granite Inc</td><td>18 tons</td><td>3,24,000/-</td></tr>
              <tr><td>4</td><td>SSE/EXP/004</td><td className="x">02.05.26</td><td>Kenya Stone Works</td><td>22 MT</td><td className="x">?3,96,000.00</td></tr>
              <tr><td className="tot">Grand Total</td><td /><td /><td /><td /><td className="tot">18,95,000.00</td></tr>
              <tr><td className="t" colSpan={6}>Prepared by: Accounts Dept</td></tr>
            </tbody>
          </table>
        ) : (
          <table className="mini-sheet">
            <tbody>
              <tr><td className="h">invoice_no</td><td className="h">invoice_date</td><td className="h">buyer_name</td><td className="h">quantity</td><td className="h">unit</td><td className="h">fob_value_inr</td></tr>
              <tr><td>SSE/EXP/001</td><td className="chg">2026-04-05</td><td>Gulf Stone Trading FZE</td><td className="chg">25.5</td><td className="chg">MT</td><td className="chg">459000.00</td></tr>
              <tr><td>SSE/EXP/002</td><td className="chg">2026-04-17</td><td>Marmo Italia SRL</td><td className="chg">40</td><td className="chg">MT</td><td className="chg">720000.00</td></tr>
              <tr><td>SSE/EXP/003</td><td>2026-04-30</td><td>Pacific Granite Inc</td><td className="chg">18</td><td className="chg">MT</td><td className="chg">324000.00</td></tr>
              <tr><td>SSE/EXP/004</td><td className="chg">2026-05-02</td><td>Kenya Stone Works</td><td className="chg">22</td><td className="chg">MT</td><td className="chg">396000.00</td></tr>
            </tbody>
          </table>
        )}
        <p className="sheet-caption" style={{ marginTop: "1.5rem", maxWidth: "30rem" }}>
          {view === "messy"
            ? "Four date formats, amounts in lakh, units inside the quantity, a rupee sign broken by Windows encoding, and a totals row pretending to be data."
            : "Titles, the totals row and the serial-number column are gone. Dates, units and rupee amounts are typed, and every change was shown to a person before it happened."}
        </p>
        {view === "clean" && (
          <div className="what-happened">
            <ul>
              <li>Skipped 2 title rows and the &quot;Prepared by&quot; note</li>
              <li>Removed the Grand Total row and the Sr No counter</li>
              <li>Read <b>Tarikh</b> as invoice date and <b>Consignee</b> as buyer name</li>
              <li>Turned <b>7.2 Lakh</b> into 720000 and <b>?3,96,000.00</b> into 396000</li>
              <li>Split <b>25.5 MT</b> into quantity 25.5 and unit MT</li>
            </ul>
            <div className="sheet-stamp" aria-hidden>Approved</div>
          </div>
        )}
      </aside>
    </main>
  );
}
