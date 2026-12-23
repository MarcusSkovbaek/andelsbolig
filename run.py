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
    ap.add_argument("--max-age-hours", type=float, default=2.5, help="med --update: maks. alder på gemte sider")
    ap.add_argument("--accept", action="store_true", help="godkend en stor ændring, som datakontrollen ellers stopper")
    ap.add_argument("--limit", type=int, default=None, help="begræns antal (til test)")
    ap.add_argument("--refresh", action="store_true", help="ignorér cache og hent siderne igen")
    args = ap.parse_args()
    if args.refresh:
        os.environ["ANDEL_REFRESH"] = "1"
    if args.accept:
        os.environ["ANDEL_ACCEPT"] = "1"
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
    # en mislykket ugentlig indsamling prøves igen efter et døgn, ikke ved hver kørsel
    tried = state.get("full_failed")
    if full and not args.full and tried and (now - datetime.datetime.fromisoformat(tried)).total_seconds() < 22 * 3600:
        full = False
    before = _counts()
    os.environ["ANDEL_MAX_AGE_HOURS"] = str(args.max_age_hours)
    # Status først: den må aldrig vente på eller vælte sammen med den ugentlige indsamling.
    for s in ("waitly", "validate", "build"):
        run_step(s, args)
    if full:
        backup = _read_files(WEEKLY_FILES)
        ok = weekly()
        try:
            for s in ("waitly", "validate", "build"):  # Waitly-siderne ligger nu i cachen
                run_step(s, args)
            _check_data()
        except (Exception, SystemExit) as e:
            if not ok:
                raise
            print(f"  ! de nye ugentlige data kan ikke bruges ({e}); de forrige gendannes")
            ok = False
            _write_files(backup)
            for s in ("waitly", "validate", "build"):
                run_step(s, args)
        if ok:
            state["last_full"] = now.isoformat(timespec="seconds")
            state.pop("full_failed", None)
        else:
            state["full_failed"] = now.isoformat(timespec="seconds")
    after = _counts()
    state.update(last_update=now.isoformat(timespec="seconds"), counts=after, counts_before=before, full=full)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    print(f"update: {before} → {after}" + (" (inkl. collect + match)" if full else ""))
    return 0


WEEKLY_FILES = ("foreninger.json", "candidates.json", "ids.json", os.path.join("read", "reads.json"))
WEEKLY_BUDGET = 90 * 60  # sekunder i alt til collect + match + read (normalt ca. 1 time)


def _read_files(names) -> dict:
    out = {}
    for n in names:
        p = os.path.join(ROOT, "data", n)
        if os.path.exists(p):
            with open(p, "rb") as f:
                out[n] = f.read()
    return out


def _write_files(files: dict) -> None:
    for n, b in files.items():
        with open(os.path.join(ROOT, "data", n), "wb") as f:
            f.write(b)


def _check_data() -> None:
    import subprocess
    p = os.path.join(ROOT, "tests", "check_data.py")
    if os.path.exists(p) and subprocess.run([sys.executable, p]).returncode:
        raise RuntimeError("konsistenstjekket fejlede")


def weekly() -> bool:
    """Andelsbasen og foreningernes egne sider (kun til links/beskrivelser), højst ugentligt. Kører i egne
    processer med fælles tidsgrænse. Fejler det, eller skrumper resultatet, gendannes de forrige data."""
    import subprocess
    import time

    def sizes():
        names = ("foreninger.json", os.path.join("read", "reads.json"))
        files = _read_files(names)
        rec, reads = (json.loads(files.get(p) or b"[]") for p in names)
        return len(rec), sum(1 for r in reads if r.get("ok"))

    backup, old = _read_files(WEEKLY_FILES), sizes()
    end, why = time.time() + WEEKLY_BUDGET, None
    env = dict(os.environ, ANDEL_MAX_AGE_HOURS=str(7 * 24))
    for s in ("collect", "match", "read"):
        try:
            code = subprocess.run([sys.executable, os.path.join(ROOT, "run.py"), "--step", s], env=env, timeout=max(1, end - time.time())).returncode
        except subprocess.TimeoutExpired:
            code = "tidsgrænsen"
        if code:
            why = f"{s} fejlede ({code})"
            break
    if not why:
        new = sizes()
        if new[0] < 0.98 * old[0] or new[1] < 0.9 * old[1]:
            why = f"resultatet skrumpede fra {old} til {new} (foreninger, læste sider)"
    if why:
        print(f"  ! ugentlig indsamling: {why}. De forrige data beholdes; nyt forsøg i morgen.")
        _write_files(backup)
    return not why


def _counts():
    p = os.path.join(ROOT, "data", "recs.json")
    if not os.path.exists(p):
        return {}
    recs = json.load(open(p, encoding="utf-8"))
    return {k: sum(1 for r in recs if r.get("s") == k) for k in ("open", "closed", "nv")}


if __name__ == "__main__":
    main()
