"""Measure all inter-class matchups with the same C++ bot on both seats."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction
import hashlib
from itertools import combinations
import json
import math
import os
from pathlib import Path
import tempfile

if __package__:
    from . import aviation
    from .match import duel, resolve_player
    from .simulation import HULLS, MAPS
else:
    import aviation
    from match import duel, resolve_player
    from simulation import HULLS, MAPS


def configure_experiment(aa_base, cv_launch_seconds, dive_ticks):
    """Each balance worker owns its copy of the rule module; live duels keep defaults."""
    aviation.AA_BASE = aa_base
    aviation.CV_LAUNCH_CD = cv_launch_seconds * aviation.HZ
    aviation.DIVE_TICKS = dive_ticks


def duration_ticks(value):
    """Parse the decimal as written so floating-point rounding cannot admit a partial tick."""
    try:
        seconds = float(value)
        if math.isfinite(seconds) and seconds > 0:
            ticks = Fraction(value) * aviation.HZ
            if ticks.denominator == 1:
                return ticks.numerator
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected a finite positive duration in whole simulation ticks")


def run_case(case):
    binary, hulls, chart, seed = case
    metrics = [dict(launches=0, landings=0, losses=0, drops=0, air_hits=0, air_damage=0, storm=0)
               for _ in hulls]
    final_hp = []

    def record(game):
        for e in game.events:
            kind = e["type"]
            if kind in ("launch", "land", "plane_down"):
                metric = {"launch": "launches", "land": "landings", "plane_down": "losses"}[kind]
                metrics[e["owner"]][metric] += e["count"] if kind == "plane_down" else 1
            elif kind == "fire" and "group" in e:
                metrics[e["owner"]]["drops"] += 1
            elif kind == "hit" and "group" in e:
                metrics[e["owner"]]["air_hits"] += 1
                metrics[e["owner"]]["air_damage"] += e["damage"]
            elif kind == "storm":
                metrics[e["target"]]["storm"] += e["damage"]
        if game.result is not None:
            final_hp.extend(s.hp for s in game.ships)

    _, result = duel((binary, binary), hulls, chart, seed=seed, on_tick=record)
    if "faults" in result:
        raise RuntimeError(f"{hulls} {chart} seed {seed}: {result}")
    for m in metrics:
        m["storm"] = round(m["storm"], 3)
    return dict(hulls=hulls, map=chart, seed=seed, hp=final_hp, metrics=metrics, **result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot", default="baseline")
    parser.add_argument("--seeds", type=int, nargs="+", default=[7, 31])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--aa-base", type=float, default=aviation.AA_BASE,
                        help="experiment: anti-air damage multiplier for ships and fighters")
    parser.add_argument("--cv-launch-seconds", type=int, default=aviation.CV_LAUNCH_CD // aviation.HZ,
                        help="experiment: CV launch cooldown in seconds (CVE unchanged)")
    parser.add_argument("--dive-seconds", type=duration_ticks, dest="dive_ticks", metavar="SECONDS",
                        default=aviation.DIVE_TICKS,
                        help="experiment: bomber dive duration in seconds, in whole simulation ticks")
    parser.add_argument("--carriers-only", action="store_true", help="measure only pairs containing CV or CVE")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.workers < 1 or len(args.seeds) != len(set(args.seeds)):
        parser.error("use positive workers and distinct seeds")
    if not math.isfinite(args.aa_base) or args.aa_base < 0 or args.cv_launch_seconds < 1:
        parser.error("use a finite nonnegative AA base and a positive CV launch cooldown")
    bot_name, binary = resolve_player(args.bot)
    cases = [(binary, seats, chart, seed) for a, b in combinations(HULLS, 2)
             if not args.carriers_only or a in ("cve", "cv") or b in ("cve", "cv")
             for chart in MAPS for seed in args.seeds for seats in ((a, b), (b, a))]
    rows = []
    with ProcessPoolExecutor(args.workers, initializer=configure_experiment,
                             initargs=(args.aa_base, args.cv_launch_seconds, args.dive_ticks)) as pool:
        for row in pool.map(run_case, cases):
            rows.append(row)
            if len(rows) % 10 == 0:
                print(f"{len(rows)} / {len(cases)}", flush=True)
    report = dict(rules_version=3, bot=bot_name, binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                  experiment=dict(aa_base=args.aa_base, cv_launch_seconds=args.cv_launch_seconds,
                                  dive_seconds=args.dive_ticks / aviation.HZ, carriers_only=args.carriers_only),
                  seeds=args.seeds, maps=list(MAPS), games=rows)
    path = args.output.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        # One row per game keeps individual outcomes easy to inspect and diff.
        with tmp.open("w", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({k:v for k,v in report.items() if k != "games"})[:-1] + ',"games":[\n')
            out.write(",\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n]}\n")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    for hull in HULLS:
        games = [r for r in rows if hull in r["hulls"]]
        wins = sum(r["hulls"][r["winner"]] == hull for r in games)
        print(f"{hull.upper():3}  {wins}/{len(games)}  {wins/len(games):.1%}")
    print(path)


if __name__ == "__main__":
    main()
