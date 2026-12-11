#!/usr/bin/env python3
"""Andelsbolig-ventelister – kør pipelinen.

    python run.py --all                 # hele pipelinen
    python run.py --step waitly         # ét trin: collect | match | read | waitly | validate | build
    python run.py --step read --limit 20
    python run.py --from validate       # fra et trin og frem
    python run.py --test                # unit-tests
    python run.py --update              # planlagt opdatering (2× dagligt): waitly → validate → build;
                                        # Waitly-siderne hentes igen, hvis den gemte kopi er > 10 t gammel;
                                        # collect + match + read køres med, når de er > 7 dage gamle (eller med --full)
"""
import datetime
import json
import argparse
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))

STEPS = ["collect", "match", "read", "waitly", "validate", "build"]


def run_step(name, args):
    mod = __import__(name)
    print(f"== {name}")
    mod.run(args)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--all", action="store_true", help="kør alle fem trin")
    g.add_argument("--step", choices=STEPS, help="kør ét trin")
    g.add_argument("--from", dest="frm", choices=STEPS, help="kør fra dette trin og frem")
    g.add_argument("--test", action="store_true", help="kør unit-tests")
    g.add_argument("--update", action="store_true", help="planlagt opdatering (bruges 2× dagligt)")
    ap.add_argument("--full", action="store_true", help="med --update: kør også collect + match")
    ap.add_argument("--max-age-hours", type=float, default=10, help="med --update: maks. alder på gemte sider")
    ap.add_argument("--limit", type=int, default=None, help="begræns antal (til test)")
    ap.add_argument("--refresh", action="store_true", help="ignorér cache og hent siderne igen")
    args = ap.parse_args()
    if args.refresh:
        os.environ["ANDEL_REFRESH"] = "1"
    if args.test:
        suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests"), pattern="test_*.py")
        sys.exit(0 if unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful() else 1)
    if args.update:
        sys.exit(update(args))
    steps = STEPS if args.all else [args.step] if args.step else STEPS[STEPS.index(args.frm):]
    for s in steps:
        run_step(s, args)


STATE = os.path.join(ROOT, "data", "update_state.json")


def update(args) -> int:
    """Planlagt opdatering. Statusreglerne er deterministiske (pipeline/classify.py),
    så opdateringen kræver ingen sprogmodel. Manuelle afgørelser i data/overrides.json
    bevares; ændringer i forhold til en bekræftet status havner i data/review_queue.json."""
    os.chdir(ROOT)
    state = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {}
    now = datetime.datetime.now()
    last_full = state.get("last_full")
    full = args.full or not last_full or (now - datetime.datetime.fromisoformat(last_full)).days >= 7
    before = _counts()
    if full:
        # Andelsbasen og foreningernes egne sider (kun til links/beskrivelser) hentes højst ugentligt.
        os.environ["ANDEL_MAX_AGE_HOURS"] = str(7 * 24)
        for s in ("collect", "match", "read"):
            run_step(s, args)
        state["last_full"] = now.isoformat(timespec="seconds")
    os.environ["ANDEL_MAX_AGE_HOURS"] = str(args.max_age_hours)
    for s in ("waitly", "validate", "build"):
        run_step(s, args)
    after = _counts()
    state.update(last_update=now.isoformat(timespec="seconds"), counts=after, counts_before=before, full=full)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    print(f"update: {before} → {after}" + (" (inkl. collect + match)" if full else ""))
    return 0


def _counts():
    p = os.path.join(ROOT, "data", "recs.json")
    if not os.path.exists(p):
        return {}
    recs = json.load(open(p, encoding="utf-8"))
    return {k: sum(1 for r in recs if r.get("s") == k) for k in ("open", "closed", "nv")}


if __name__ == "__main__":
    main()
