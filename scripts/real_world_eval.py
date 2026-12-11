"""Score OnboardIQ on real files against hand labels: python scripts/real_world_eval.py <data_dir>

The files themselves are not in the repo (see bench/real/labels.json for where each comes from).
Mapping only, no LLM, no memory: the first time OnboardIQ sees each file.
"""
import json
import sys
from pathlib import Path

from onboardiq.pipeline import run_import
from onboardiq.schema import load_schema

LABELS = json.loads((Path(__file__).parent.parent / "bench/real/labels.json").read_text())["files"]


def main(data_dir: str) -> None:
    tot = right = auto = auto_right = 0
    print("| File | Columns | Correct | Auto-applied | Auto correct | Wrong but sent to review | Tables found |")
    print("|---|---|---|---|---|---|---|")
    for name, spec in LABELS.items():
        res = run_import(Path(data_dir) / name, load_schema(spec["schema"]))
        truth, accept = spec["truth"], spec.get("accept", {})
        n = c = a = ac = wrong_review = 0
        for m in res.mappings:
            got = m.targets[0] if m.targets else "NONE"
            want = truth.get(m.source, "NONE")
            ok = got == want or got in accept.get(m.source, [])
            n += 1
            c += ok
            if m.route == "auto":
                a += 1
                ac += ok
            elif not ok:
                wrong_review += 1
        tot, right, auto, auto_right = tot + n, right + c, auto + a, auto_right + ac
        print(f"| {name} | {n} | {c} ({c / n:.0%}) | {a} | {ac}/{a} | {wrong_review} | {len(res.tables)} |")
    print(f"\n**All files:** {right}/{tot} columns correct ({right / tot:.1%}); "
          f"{auto} auto-applied, {auto_right} of them correct ({auto_right / max(1, auto):.0%}).")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "bench_data/real")
