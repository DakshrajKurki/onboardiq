"""Command line: `onboardiq map`, `onboardiq profile`, `onboardiq bench`."""
from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table as RTable

from .mapper import MapConfig
from .pipeline import build_output, run_import
from .rerank import LLMConfig
from .schema import builtin_schemas

app = typer.Typer(add_completion=False, help="OnboardIQ: messy spreadsheet -> clean target schema, human-approved.")
console = Console()


@app.command("set-key")
def set_key_cmd(provider: str = typer.Argument(..., help="groq | gemini | openai")):
    """Store an LLM API key privately in ~/.onboardiq/.env (typed hidden, owner-only file)."""
    from .rerank import PROVIDERS, mask_key, save_key

    if provider not in PROVIDERS or provider == "ollama":
        raise typer.BadParameter("choose groq, gemini or openai (Ollama needs no key)")
    key = typer.prompt(f"Paste your {provider} API key (hidden)", hide_input=True).strip()
    if len(key) < 20:
        raise typer.BadParameter("that does not look like an API key")
    path = save_key(provider, key)
    console.print(f"Saved {mask_key(key)} to {path} (only you can read it). Check it with: onboardiq llm-check")


@app.command("llm-check")
def llm_check_cmd(ping: bool = typer.Option(True, "--ping/--no-ping", help="Send one tiny test request")):
    """Show which LLM OnboardIQ will use, with the key masked, and test it."""
    from .rerank import DATA_NOTES, mask_key, rerank
    from .schema import load_schema

    cfg = LLMConfig.from_env()
    if not cfg:
        console.print("No LLM configured: OnboardIQ runs on its own signals only. Add one with: onboardiq set-key gemini")
        raise typer.Exit()
    console.print(f"Provider [bold]{cfg.provider}[/]  model {cfg.model}  key {mask_key(cfg.api_key)}")
    if cfg.provider in DATA_NOTES:
        console.print(f"[dim]{DATA_NOTES[cfg.provider]}[/]")
    if ping:
        schema = load_schema("export_manifest")
        item = {"source": "Inv Dt", "evidence": "Inv Dt | type: date | patterns: date 100% | samples: 01/04/2026",
                "candidates": ["invoice_date", "invoice_no"]}
        cfg.cache_dir = Path("/tmp") / "onboardiq-llm-check"  # don't reuse a cached answer
        try:
            decisions, usage = rerank(schema, [item], cfg)
        except Exception as e:  # message only: it never contains the key
            console.print(f"[red]Test request failed:[/] {type(e).__name__}: {str(e)[:200]}")
            raise typer.Exit(1)
        ok = decisions and decisions[0].target == "invoice_date"
        console.print(("[green]Works:[/] " if ok else "[yellow]Answered, but oddly:[/] ")
                      + f"'Inv Dt' → {decisions[0].target if decisions else 'nothing'}  ({usage.get('total_tokens', '?')} tokens)")


@app.command("schemas")
def schemas_cmd():
    """List built-in target schemas."""
    for s in builtin_schemas():
        console.print(f"• {s}")


@app.command("map")
def map_cmd(
    file: Path = typer.Argument(..., exists=True, help="CSV or Excel file to import"),
    schema: str = typer.Option("export_manifest", "--schema", "-s", help="Built-in schema name or path to YAML"),
    out: Path | None = typer.Option(None, "--out", "-o", help="Write clean output (.csv or .parquet)"),
    cards_json: Path | None = typer.Option(None, "--cards", help="Write all fix cards as JSON"),
    customer: str | None = typer.Option(None, "--customer", help="Customer id for mapping memory"),
    llm: bool = typer.Option(False, "--llm", help="Use the LLM reranker (key from `onboardiq set-key`)"),
):
    """Map a messy file onto a target schema and show every decision."""
    memory = None
    if customer:
        from .memory import MappingMemory

        memory = MappingMemory()
    cfg = MapConfig(llm=LLMConfig.from_env() if llm else None)
    res = run_import(file, schema, customer=customer, cfg=cfg, memory=memory)
    s = res.summary()
    console.print(f"[bold]{file.name}[/] → [cyan]{res.schema.name}[/]  table {s['table']['name']} "
                  f"({s['table']['rows']} rows × {s['table']['cols']} cols, header on row {s['table']['header_row']})")
    for c in res.cards:
        if c.kind == "structure":
            console.print(f"  [dim]structure[/] {c.title}")
    t = RTable("Source column", "→ Target", "p", "Route", "Why")
    colors = {"auto": "green", "review": "yellow", "manual": "red"}
    for m in res.mappings:
        t.add_row(m.source, " + ".join(m.targets) or "[dim]NONE[/]", f"{m.probability:.2f}",
                  f"[{colors[m.route]}]{m.route}[/]", m.reason[:60])
    console.print(t)
    if s["missing_required"]:
        console.print(f"[red]Missing required fields:[/] {', '.join(s['missing_required'])}")
    df, more = build_output(res)
    for c in more:
        console.print(f"  [magenta]{c.kind}[/] {c.title}" + (f" — {c.detail}" if c.detail else ""))
    if out:
        df.write_parquet(out) if out.suffix == ".parquet" else df.write_csv(out)
        console.print(f"[green]Wrote {len(df)} rows → {out}[/]")
    if cards_json:
        cards_json.write_text(json.dumps([c.model_dump() for c in res.cards + more], indent=2, default=str))


@app.command("profile")
def profile_cmd(file: Path = typer.Argument(..., exists=True)):
    """Show the detected table and column profiles."""
    from .ingest import load_main_table
    from .profile import profile_table, quality_score

    table, tables, cards = load_main_table(file)
    profiles = profile_table(table)
    console.print(f"{len(tables)} table(s); using {table.name} {table.shape}; quality score {quality_score(profiles)}")
    t = RTable("Column", "Type", "Nulls", "Distinct", "Samples")
    for p in profiles:
        t.add_row(p.name, p.inferred_type, f"{p.null_rate:.0%}", f"{p.distinct_ratio:.0%}", ", ".join(p.samples[:3]))
    console.print(t)


@app.command("bench")
def bench_cmd(
    out_dir: Path = typer.Option(Path("bench_out"), help="Where to write data and the report"),
    dev_customers: int = typer.Option(30, help="Customers in the calibration (dev) split"),
    test_customers: int = typer.Option(25, help="Customers in the test split (2 files each)"),
    fit: bool = typer.Option(True, help="Re-fit the calibrator on the dev split"),
    no_ablations: bool = typer.Option(False, help="Skip the ablation table"),
    test_seed: int = typer.Option(3031, help="Seed of the held-out test split (never used for tuning)"),
    llm: bool = typer.Option(False, "--llm", help="Add an LLM-rerank row (GROQ_API_KEY or ONBOARDIQ_LLM_BASE_URL)"),
):
    """Generate the benchmark, fit calibration on dev, and report results on test."""
    from importlib import resources

    from .bench.generator import generate
    from .bench.run import fit_calibrator, run_benchmark, to_markdown
    from .calibrate import Calibrator
    from .retrieve import Embedder

    embedder = Embedder()
    dev = generate(out_dir / "dev", dev_customers, 2, seed=1001, unseen="A")
    test = generate(out_dir / "test", test_customers, 2, seed=test_seed, unseen="B")
    console.print(f"dev: {len(dev)} files · test: {len(test)} files · embedder: {embedder.backend}")
    if fit:
        cal = fit_calibrator(dev, embedder)
        target = Path(str(resources.files("onboardiq") / "data" / "calibration.json"))
        cal.save(target)
        console.print(f"calibrator fitted on {cal.meta['n_train']} dev columns; auto threshold {cal.t_auto}")
    cal = Calibrator.load()
    llm_cfg = LLMConfig.from_env() if llm else None
    if llm and llm_cfg is None:
        raise typer.BadParameter("set GROQ_API_KEY (or ONBOARDIQ_LLM_BASE_URL for Ollama) to use --llm")
    report = run_benchmark(test, cal, embedder, ablations=not no_ablations, llm=llm_cfg)
    (out_dir / "report.json").write_text(json.dumps(report, indent=2))
    md = to_markdown(report)
    (out_dir / "report.md").write_text(md)
    console.print(md)


@app.command("bench-public")
def bench_public_cmd(gdc_dir: Path = typer.Argument(..., exists=True, help="Path to GDC_new (scripts/fetch_gdc.sh)"),
                     out: Path = typer.Option(Path("docs/benchmark_public.md"), help="Markdown report path")):
    """Score the mapper on the public GDC benchmark (MRR, as in the Magneto paper)."""
    from .bench.public import evaluate, to_markdown
    from .retrieve import Embedder

    rep = evaluate(gdc_dir, Embedder())
    md = to_markdown(rep)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md)
    out.with_suffix(".json").write_text(json.dumps(rep, indent=2))
    console.print(md)


@app.command("serve")
def serve_cmd(host: str = "127.0.0.1", port: int = 8000, reload: bool = False):
    """Run the API and (if built) the review UI at http://HOST:PORT."""
    import uvicorn

    uvicorn.run("onboardiq.server:app", host=host, port=port, reload=reload)


@app.command("mcp")
def mcp_cmd():
    """Run the MCP server over stdio (for Claude Desktop, Cursor, ...)."""
    from .mcp_server import mcp

    mcp.run()


if __name__ == "__main__":
    app()
