// Static demo mode (NEXT_PUBLIC_DEMO=1): the UI runs on frozen, real engine output for the sample
// files, and review decisions are applied in the browser. Uploading a new file needs the server.
import type { Card, Demo, MappingView, Preview, SchemaInfo, SessionState } from "./api";

type Store = { state: SessionState; preview: Preview; undo: SessionState[] };
const sessions: Record<string, Store> = {};
let indexCache: { demos: Demo[]; schemas: SchemaInfo[] } | null = null;

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));

async function index() {
  if (!indexCache) indexCache = await (await fetch("demo/index.json")).json();
  return indexCache!;
}

function get(sid: string): Store {
  const s = sessions[sid];
  if (!s) throw new Error("Session expired. Open the sample file again.");
  return s;
}

function commit(sid: string, mutate: (st: SessionState) => void, audit: SessionState["audit"][number]): SessionState {
  const s = get(sid);
  s.undo.push(clone(s.state));
  const next = clone(s.state);
  mutate(next);
  next.audit = [...next.audit, audit];
  next.can_undo = true;
  s.state = next;
  return clone(next);
}

function setCard(st: SessionState, id: string, patch: Partial<Card>) {
  st.cards = st.cards.map((c) => (c.id === id ? { ...c, ...patch } : c));
}

function titleFor(m: MappingView) {
  return m.targets.length ? `'${m.source}' → ${m.targets.join(" + ")}` : `Leave out '${m.source}'`;
}

export const demoApi = {
  schemas: async () => (await index()).schemas,
  demos: async () => (await index()).demos,
  startDemo: async (id: string): Promise<SessionState> => {
    const data = await (await fetch(`demo/${id}.json`)).json();
    sessions[id] = { state: data.state, preview: data.preview, undo: [] };
    return clone(data.state);
  },
  upload: async (): Promise<SessionState> => {
    throw new Error("This is the static demo, so it can only open the sample files. To import your own file, run it locally: pip install -e \".[server]\" then onboardiq serve.");
  },
  decide: async (sid: string, cardId: string, action: string, targets?: string[]) => {
    const now = Date.now() / 1000;
    const m0 = get(sid).state.mappings.find((m) => m.card === cardId);
    return commit(sid, (st) => {
      st.mappings = st.mappings.map((m) => {
        if (action === "edit" && targets && m.card !== cardId && m.targets.some((t) => targets.includes(t))) {
          const rest = m.targets.filter((t) => !targets.includes(t));
          return { ...m, targets: rest };
        }
        if (m.card !== cardId) return m;
        if (action === "approve") return { ...m, status: "approved" };
        if (action === "reject") return { ...m, status: "rejected" };
        if (action === "reset") return { ...m, status: "pending" };
        return { ...m, targets: targets ?? [], status: "approved", origin: "human", probability: 1, reason: "set by you" };
      });
      const m = st.mappings.find((x) => x.card === cardId)!;
      setCard(st, cardId, { status: m.status, title: titleFor(m) });
    }, { ts: now, action, card: cardId, title: m0 ? titleFor(m0) : null, actor: "reviewer" });
  },
  approveAll: async (sid: string, min = 0) => {
    const pick = (m: MappingView) => m.status === "pending" && m.probability >= min;
    const ids = new Set(get(sid).state.mappings.filter(pick).map((m) => m.card));
    return commit(sid, (st) => {
      st.mappings = st.mappings.map((m) => (ids.has(m.card) ? { ...m, status: "approved" } : m));
      st.cards = st.cards.map((c) => (ids.has(c.id) ? { ...c, status: "approved" } : c));
    }, { ts: Date.now() / 1000, action: "approve_all", card: null, title: null, count: ids.size });
  },
  csvText: async (sid: string) => (await fetch(`demo/${sid}_csv.csv`)).text(),
  undo: async (sid: string) => {
    const s = get(sid);
    const prev = s.undo.pop();
    if (!prev) throw new Error("Nothing to undo");
    prev.audit = [...s.state.audit, { ts: Date.now() / 1000, action: "undo", card: null, title: null }];
    prev.can_undo = s.undo.length > 0;
    s.state = prev;
    return clone(prev);
  },
  selectTable: async (): Promise<SessionState> => {
    throw new Error("Switching tables needs the local server in this demo.");
  },
  remember: async (sid: string) => {
    const st = get(sid).state;
    const n = st.mappings.filter((m) => m.status === "approved" || m.status === "rejected").length;
    return { remembered: n, customer: "this customer" };
  },
  preview: async (sid: string) => clone(get(sid).preview),
  exportUrl: (sid: string, fmt: "csv" | "parquet" | "dbt") =>
    fmt === "dbt" ? `demo/${sid}_dbt.zip` : `demo/${sid}_csv.csv`,
  eventsUrl: () => "",
};
