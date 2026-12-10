// Typed client for the OnboardIQ API. In production the UI is served by the API (same origin);
// in development set NEXT_PUBLIC_API_BASE=http://localhost:8000.
export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "";

export type Route = "auto" | "review" | "manual";
export type CardStatus = "auto" | "pending" | "approved" | "rejected";

export interface Card {
  id: string;
  kind: "structure" | "mapping" | "transform" | "validation";
  title: string;
  detail: string;
  confidence: number | null;
  status: CardStatus;
  affected_rows: number | null;
  before: string[];
  after: string[];
  op: Record<string, unknown> | null;
}

export interface MappingView {
  source: string;
  index: number;
  targets: string[];
  probability: number;
  route: Route;
  origin: string;
  relation: string;
  reason: string;
  candidates: [string, number][];
  evidence: { lexical: number; semantic: number; value: number };
  card: string;
  status: CardStatus;
}

export interface Field {
  name: string;
  type: string;
  required: boolean;
  description: string;
  allowed?: string[] | null;
}

export interface TraceEvent {
  stage: string;
  message: string;
  level: "info" | "detail" | "fix" | "good" | "warn";
  ms: number | null;
}

export interface SessionState {
  id: string;
  summary: {
    file: string;
    schema: string;
    table: { name: string; rows: number; cols: number; header_row: number };
    routes: Record<Route, number>;
    mapped_fields: string[];
    missing_required: string[];
    llm_calls?: number;
  };
  schema: { name: string; description: string; fields: Field[] };
  source: { header: string[]; rows: (string | null)[][]; tables: { name: string; rows: number; cols: number; header: string[] }[] };
  profiles: { name: string; index: number; type: string; null_rate: number; distinct_ratio: number; samples: string[]; patterns: Record<string, number> }[];
  mappings: MappingView[];
  cards: Card[];
  fix_cards: Card[];
  quality: { fields_covered: number; fields_total: number; required_covered: number; required_total: number; valid_cells: number; cells: number };
  time: { manual_seconds: number; assisted_seconds: number; basis: string };
  trace: TraceEvent[];
  audit: { ts: number; action: string; card: string | null; title: string | null; actor?: string; before?: unknown; after?: unknown; count?: number }[];
  can_undo: boolean;
}

export interface Preview {
  columns: string[];
  rows: Record<string, { v: string | null; raw: string | null; changed: boolean; invalid: boolean }>[];
  total_rows: number;
  fix_cards: Card[];
}

export interface Demo { id: string; file: string; schema: string; customer: string }
export interface SchemaInfo { name: string; description: string; fields: Field[] }

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

const post = <T,>(path: string, body?: unknown) =>
  call<T>(path, {
    method: "POST",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });

const serverApi = {
  schemas: () => call<SchemaInfo[]>("/api/schemas"),
  demos: () => call<Demo[]>("/api/demos"),
  startDemo: (id: string) => post<SessionState>(`/api/demos/${id}`),
  upload: (file: File, schema: string, customer: string, llmKey: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("schema", schema);
    if (customer) fd.append("customer", customer);
    if (llmKey) fd.append("llm_key", llmKey);
    return call<SessionState>("/api/imports", { method: "POST", body: fd });
  },
  decide: (sid: string, cardId: string, action: string, targets?: string[]) =>
    post<SessionState>(`/api/imports/${sid}/cards/${cardId}`, { action, targets }),
  approveAll: (sid: string, min: number) => post<SessionState>(`/api/imports/${sid}/approve-all?min_probability=${min}`),
  undo: (sid: string) => post<SessionState>(`/api/imports/${sid}/undo`),
  selectTable: (sid: string, i: number) => post<SessionState>(`/api/imports/${sid}/table/${i}`),
  remember: (sid: string) => post<{ remembered: number; customer: string | null }>(`/api/imports/${sid}/remember`),
  preview: (sid: string, limit = 120) => call<Preview>(`/api/imports/${sid}/preview?limit=${limit}`),
  exportUrl: (sid: string, fmt: "csv" | "parquet" | "dbt") => `${API_BASE}/api/imports/${sid}/export?fmt=${fmt}`,
  csvText: async (sid: string) => (await fetch(`${API_BASE}/api/imports/${sid}/export?fmt=csv`)).text(),
  eventsUrl: (sid: string) => `${API_BASE}/api/imports/${sid}/events`,
};

import { demoApi } from "./demo";

export const DEMO = process.env.NEXT_PUBLIC_DEMO === "1";
export const api: typeof serverApi = DEMO ? (demoApi as unknown as typeof serverApi) : serverApi;
