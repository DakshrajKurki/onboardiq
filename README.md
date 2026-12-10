# OnboardIQ

**Import any customer's messy spreadsheet into a clean target schema in minutes, with a human approving every fix, and an honest benchmark that says how often it is right.**

**[Try the live demo](https://onboardiq-smoky.vercel.app)**: open a sample register, approve the fixes, download the clean CSV or dbt project. No sign-up; sample files only, all fictional.

![OnboardIQ review flow: open a messy export register, approve mappings with one key, see the clean data](docs/img/demo.gif)

Customer onboarding often stalls on one file: an export register with title rows, a two-row header, `Qty` values like "25.5 MT", `₹4,59,000/-`, `7.2 Lakh`, dates in three formats, a totals row, and columns called *Tarikh*, *Consignee* and *Inv#*. OnboardIQ:

- finds the real table
- maps every column to your schema with a calibrated confidence
- shows each fix as a card you approve with one key
- remembers what you approved for that customer
- exports clean typed data plus a ready-to-run **dbt project and data contract**

It runs as a web app, a CLI, a Python library and an **MCP server**, so Claude or Cursor can drive an import too.

---

## Results

### Held-out synthetic benchmark: 50 messy Indian trade files, 658 columns

The test split uses header phrasings that appear in **no schema synonym list** and were never used for tuning or calibration. The test seed was fixed after development finished.

| Pipeline stage (cumulative) | Top-1 accuracy | Match precision | Match recall | Match F1 |
|---|---|---|---|---|
| 1. Lexical header matching only | 73.2% | 73.2% | 87.0% | 79.5% |
| 2. + semantic similarity | 82.7% | 81.7% | 88.4% | 84.9% |
| 3. + value validators (GSTIN checksum, dates, ₹…) | 87.8% | 87.7% | 92.4% | 90.0% |
| 4. + global one-to-one assignment (Hungarian) | 93.3% | 94.9% | 94.2% | 94.6% |
| **5. + 1:N split templates (full pipeline)** | **94.5%** | **96.4%** | **95.7%** | **96.0%** |

| What matters to an onboarding team | Result |
|---|---|
| Columns auto-applied without review | **76.6%**, at **98.8% precision** (target 98%, set on the dev split) |
| Columns needing a human on the **second file from the same customer** | **23.4% → 0.6%** with per-customer memory |
| Calibration error (ECE) | 0.022 |
| Header-row detection (titles, grouped headers, blank gaps, side tables) | 100% |
| Parser accuracy on correctly mapped columns | 98.3% of cells |
| Median time per file (CPU, no LLM) | ~45 ms |

### Public benchmark: GDC (Magneto, PVLDB 2025)

This is real data: 10 biomedical source tables mapped onto a **736-column** target schema by experts. No LLM, no fine-tuning, no GDC-specific synonyms.

| Configuration | MRR | Recall@1 | Recall@5 |
|---|---|---|---|
| Lexical only | 0.469 | 40.9% | 50.8% |
| + semantic (char n-gram TF-IDF) | 0.447 | 36.3% | 54.4% |
| + value overlap with target examples | 0.459 | 35.8% | **60.1%** |

How this compares with published methods on the same data: the best earlier non-LLM methods reach at most **0.45 MRR**. Magneto reaches **0.73** zero-shot with neural embeddings, **0.81** with a GPT-4o-mini reranker, and **0.86** fine-tuned.

**What that means.** OnboardIQ's deterministic core is level with classic matchers on unfamiliar biomedical vocabulary, and clearly behind neural and LLM methods. That gap is exactly what the `bge-small` embeddings and the LLM reranker are there to close. Run `onboardiq bench-public` with `.[embeddings]` installed and an LLM key to measure it.

### Read these numbers carefully

* **All sample data is generated.** Company names in the sample files (Shree Stone Exports, Rajasthan Marble Traders, the buyers) are fictional, and so are every invoice, GSTIN and amount.

* **The headline benchmark is synthetic.** The files come from a seeded generator of realistic Indian trade spreadsheets. I wrote both the generator and the parsers, so parser accuracy is optimistic. The GDC result is the outside check.
* **No LLM was used for any number above.** The reranker is built and tested, and `onboardiq bench --llm` adds its row to the ablation table.
* **Known failures** are semantic, and I left them unpatched on purpose, because adding synonyms after seeing the test set would leak it:
  * words that need real-world meaning: `Debtor` → customer name, `Particulars` → product description, `Invoiced On` → invoice date;
  * lookalike columns filling a slot whose real column is missing: `BL Date` taking `invoice_date`.
* **"Time saved" in the UI is an estimate** from a click-count model and is labelled as one. `scripts/time_study.py` is the protocol for measuring it.

Full reports: [`docs/benchmark.md`](docs/benchmark.md) · [`docs/benchmark_public.md`](docs/benchmark_public.md)

---

## The review UI

| | |
|---|---|
| ![Landing page with a messy export register](docs/img/landing.png) | ![Workspace: source columns, mapping canvas, review queue, clean data](docs/img/workspace.png) |
| ![Ready-to-export summary](docs/img/summary.png) | ![Approve every column above a confidence threshold](docs/img/bulk.png) |

* **Live mapping**: when a file opens, its columns snap into their fields one by one as the engine's decisions replay, and a step bar tracks Read → Map → Review → Export.
* **Mapping canvas**: each column is threaded to its field. Colour shows the route (auto, review, needs you, approved) and thickness shows confidence.
* **Review queue**: the uncertain columns come first, each with its evidence (header, meaning, values) and the alternatives. Keys: `J`/`K` to move, `A` approve, `R` reject, `E` change the field, `Shift+A` approve all, `U` undo.
* **Clean data on "marble paper"**: changed cells are tinted with the original value struck through underneath. Cells that fail a check (e.g. a GSTIN checksum) are marked in red.
* **Agent log**: the steps the engine took, streamed over SSE. **Decisions** is the audit log of every human action.
* **Summary**: once nothing is waiting, a "Ready to export" screen shows clean rows, cells reformatted, layout fixes, automatic vs human decisions, and values that failed a check.
* **Bulk approval**: approve every waiting column above a confidence you choose with a slider (undoable). Filter the queue by waiting, automatic or decided.
* **Export**: clean CSV, Parquet, or a **dbt project** (seed, staging model with casts, `not_null`/`unique`/`accepted_values` tests, column lineage) plus a **data contract**. *Remember for this customer* stores the decisions so their next file maps instantly.

---

## How it works

![Architecture](docs/architecture.svg)

1. **Ingest** (`ingest.py`). Splits sheets on blank rows and columns (multi-table sheets). Scores candidate header rows, merges grouped two-row headers, and glues blocks split by a stray blank row when their column types match. Drops titles, totals rows, footers and repeated headers. Every decision becomes a **structure card**.
2. **Profile** (`profile.py`). For each column: type, null rate, samples, and pass rates for 14 validators. These include the **GSTIN mod-36 checksum**, PAN, PIN code, +91 phones, HS codes, Indian states and cities, lakh/crore amounts, "25 MT" quantities and 1…n row counters.
3. **Retrieve** (`retrieve.py`). Three signals per (column, field):
   * **Lexical**: header vs name and synonyms, with abbreviation and **Hinglish** expansion (`tarikh`, `rakam`, `matra`).
   * **Semantic**: `bge-small-en-v1.5` if installed, otherwise char n-gram TF-IDF.
   * **Value**: weighted by how much a pass proves. A GSTIN checksum is near-proof; "is a number" proves little. When the target has example values, overlap with them counts as evidence.
4. **Memory** (`memory.py`). This customer's past approvals and rejections override fresh guesses.
5. **LLM rerank** (`rerank.py`, optional). One OpenAI-compatible call per file (Groq, Ollama, …), sent only for ambiguous columns. It offers an explicit `NONE` option, **masks PII** before sending (emails, phones, IDs, person names), caches results on disk, and validates output with Pydantic. Hallucinated fields are dropped.
6. **Assign**. The Hungarian algorithm with a private `NONE` slot per column, so a field is never claimed twice.
7. **1:N templates**. `"25.5 MT"` → quantity + unit, `Full Name` → first + last, `Qty (MT)` → `unit = MT`.
8. **Calibrate and route** (`calibrate.py`). A logistic model fitted on a *separate* dev split turns raw scores into probabilities. Auto-accept is the lowest threshold that keeps dev precision ≥ 98%.
9. **Review session** (`session.py`). Approve, reject, edit, undo, approve-all, switch table, audit log. The UI, API and MCP server all go through it.
10. **Transform and validate** (`transforms.py`). Fixes are a typed DSL (`parse_date{order}`, `parse_amount`, `normalize_phone`, `map_enum`, `split_name`…). No generated code is ever executed, so every fix is auditable and replayable.
11. **Export** (`export.py`). CSV/Parquet, a dbt project, and a data contract carrying the mapping lineage and review trail.

### Why these choices

* **Deterministic first, LLM last.** Most columns are settled in ~45 ms by explainable signals. The LLM is spent once per file, only where needed, which matters with Groq's free tier at 100 requests a day.
* **Knowing when *not* to map is a feature.** Every test file has distractor columns, and `NONE` precision is reported.
* **Calibrated, not just confident.** "76.6% auto-applied at 98.8% precision" is something an onboarding team can plan around.
* **The output is a hand-off, not just a file.** An Analytics Engineer gets a dbt project whose tests encode the schema, with lineage back to the customer's original column names.

---

## Quickstart

```bash
git clone https://github.com/DakshrajKurki/onboardiq && cd onboardiq
pip install -e ".[all]"          # engine + server + MCP + bge-small embeddings + tests
make serve                       # builds the UI (needs Node 20+) → http://127.0.0.1:8000
```

The UI is also pre-built inside the package, so `pip install -e ".[server]" && onboardiq serve` works without Node.

**Static demo** (no server, sample files only): `cd web && npm run build:static` builds from the committed `web/demo-data`, then host `web/out` anywhere. On **Vercel**: import the repo, set *Root Directory* to `web`, and deploy; `web/vercel.json` sets the build command and output folder. To refresh the demo data after engine changes: `npm run build:demo` (needs the Python package installed).

```bash
onboardiq map examples/export_register_titles_totals.xlsx -s export_manifest -o clean.csv
onboardiq map examples/gst_sales_register.csv -s gst_invoice --cards cards.json
onboardiq bench                       # synthetic benchmark (≈25 s)
onboardiq bench --llm                 # + LLM rerank row (GROQ_API_KEY or ONBOARDIQ_LLM_BASE_URL)
./scripts/fetch_gdc.sh && onboardiq bench-public bench_data/gdc/GDC_new
pytest -q                             # 20 tests
```

LLM reranking: `export GROQ_API_KEY=…`, or use Ollama with `ONBOARDIQ_LLM_BASE_URL=http://localhost:11434/v1 ONBOARDIQ_LLM_MODEL=gpt-oss:20b`. In the UI you can also paste a key; it's used for that one import and never stored.

### Use it from Claude Desktop or Cursor (MCP)

```json
{ "mcpServers": { "onboardiq": { "command": "onboardiq", "args": ["mcp"] } } }
```

Tools: `list_schemas`, `profile_file`, `propose_mapping`, `decide`, `undo`, `preview`, `export` (csv/parquet/dbt), `remember`. The server tells the agent to show you the review cards before it exports anything.

### Python API

```python
from onboardiq.session import ReviewSession
from onboardiq import MappingMemory

mem = MappingMemory()
s = ReviewSession.start("register.xlsx", "export_manifest", customer="shree-stone", memory=mem)
for m in s.state()["mappings"]:
    print(m["source"], "→", m["targets"], m["probability"], m["route"])
s.decide(s.result.mapping_cards()[2].id, "edit", ["shipping_bill_no"])
s.undo()
open("import_dbt.zip", "wb").write(s.export_bytes("dbt")[0])
s.remember(mem)                         # the next file from shree-stone maps instantly
```

Bring your own schema: a YAML file of fields (`name`, `type`, `required`, `description`, `synonyms`, optional `validator`, `allowed` and `examples`). See `src/onboardiq/schemas/`.

### Deploy (free)

* **Hugging Face Spaces**: create a *Docker* Space and push this repo. The `Dockerfile` builds the UI and serves everything on port 7860. Add `GROQ_API_KEY` as a secret if you want the LLM on for everyone.
* **Render / Railway / Fly**: same Dockerfile, with `PORT` taken from the environment.
* **Split hosting**: deploy `web/` to Vercel with `NEXT_PUBLIC_API_BASE` pointing at the API, and set `ONBOARDIQ_CORS` on the API to the Vercel URL.

---

## Project layout

```
src/onboardiq/
  ingest.py profile.py retrieve.py mapper.py calibrate.py rerank.py memory.py
  transforms.py pipeline.py session.py export.py privacy.py
  server.py (FastAPI + SSE)  mcp_server.py (FastMCP)  cli.py
  validators/ (india.py: GSTIN, PAN, PIN, +91, lakh/crore, states, cities)
  schemas/ (export_manifest, gst_invoice, crm_contacts)
  bench/ (generator.py, run.py, public.py)
  web/ (built UI)  data/ (calibration.json, demo files)
web/            Next.js app: components/MappingCanvas, ReviewQueue, BottomTabs, Workspace, Landing
scripts/        fetch_gdc.sh, time_study.py, screenshots.py, demo_gif.py
docs/           benchmark reports, architecture diagram, screenshots
```

## Roadmap

- [x] Engine: structure detection, profiling, India validators, retrieve → assign → calibrate, typed transform DSL
- [x] Synthetic benchmark with unseen-header test split, ablations, calibration and memory experiments
- [x] Public GDC benchmark (MRR vs published baselines)
- [x] Per-customer memory · LLM reranker with PII masking · undo + audit log
- [x] Review UI (Next.js + React Flow) · FastAPI + SSE · MCP server · dbt + data-contract export · Docker + CI
- [ ] Run `bench --llm` and `bench-public` with bge-small + gpt-oss-20b and publish both rows
- [ ] Real customer files (anonymised, with permission) as a separate benchmark slice
- [ ] Time-to-import study (`scripts/time_study.py`) to replace the click-count estimate
- [ ] Valentine benchmark slices (data is distributed via Box/Google Drive)

## License

MIT © Dakshraj Singh Chandawat
