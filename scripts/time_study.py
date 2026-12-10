"""Time-to-import study: replace the README's click-count *estimate* with a *measured* number.

Protocol (counterbalanced, within-subject; 3-5 participants is enough for a portfolio claim):
  1. Each participant gets two comparable messy files (A and B), e.g. two generated export registers.
  2. Half do A by hand in Excel/Sheets and B with OnboardIQ; the other half the reverse.
  3. "Done" means the output matches the target schema: right columns, typed dates and amounts, no totals row.
  4. Record each run with this script, then summarise.

  python scripts/time_study.py record --participant P1 --mode manual --file A
  python scripts/time_study.py record --participant P1 --mode onboardiq --file B
  python scripts/time_study.py summary

Report the median and range, n, and the protocol, never only the best case.
"""
import argparse
import csv
import statistics
import time
from pathlib import Path

LOG = Path("time_study.csv")


def record(args):
    input(f"[{args.participant} · {args.mode} · file {args.file}] Press Enter to START the timer...")
    t0 = time.time()
    input("Press Enter when the output is DONE (matches the target schema)...")
    secs = round(time.time() - t0, 1)
    errors = input("Errors found when checking the output (number, 0 if none): ").strip() or "0"
    new = not LOG.exists()
    with LOG.open("a", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["participant", "mode", "file", "seconds", "errors"])
        w.writerow([args.participant, args.mode, args.file, secs, errors])
    print(f"Recorded {secs} s")


def summary(_):
    rows = list(csv.DictReader(LOG.open()))
    for mode in ("manual", "onboardiq"):
        t = [float(r["seconds"]) for r in rows if r["mode"] == mode]
        e = [int(r["errors"]) for r in rows if r["mode"] == mode]
        if t:
            print(f"{mode:10} n={len(t)}  median {statistics.median(t) / 60:.1f} min  "
                  f"range {min(t) / 60:.1f}-{max(t) / 60:.1f} min  errors/file {statistics.mean(e):.1f}")
    man = [float(r["seconds"]) for r in rows if r["mode"] == "manual"]
    oiq = [float(r["seconds"]) for r in rows if r["mode"] == "onboardiq"]
    if man and oiq:
        print(f"Median speed-up: {statistics.median(man) / statistics.median(oiq):.1f}x")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(required=True)
    r = sub.add_parser("record")
    r.add_argument("--participant", required=True)
    r.add_argument("--mode", choices=["manual", "onboardiq"], required=True)
    r.add_argument("--file", required=True)
    r.set_defaults(fn=record)
    s = sub.add_parser("summary")
    s.set_defaults(fn=summary)
    a = ap.parse_args()
    a.fn(a)
