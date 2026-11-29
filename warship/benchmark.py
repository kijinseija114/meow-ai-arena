"""Exercise all three trainers, all five hulls and both fourth-edition modes."""
import argparse
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
import json
from pathlib import Path
import tempfile

if __package__:
    from .match import fleet_match, resolve_player
    from .simulation import HULLS, MAPS
else:
    from match import fleet_match, resolve_player
    from simulation import HULLS, MAPS


TIERS = ("weak", "baseline", "strong")


def schedule(seed):
    hulls = list(HULLS)
    for chart, pair in zip(MAPS, combinations(TIERS, 2)):
        for left, right in (pair, pair[::-1]):
            yield "team", chart, seed, [left]*5 + [right]*5, hulls*2
    # Rotate the policy at every seat. Each tier plays every ship/spawn once.
    for shift in range(len(TIERS)):
        players = [TIERS[(i+shift) % len(TIERS)] for i in range(8)]
        yield "ffa", "narrows", seed, players, (hulls*2)[:8]


def play(case):
    mode, chart, seed, players, kinds = case
    _, result = fleet_match(mode, players, kinds, chart, seed=seed)
    if "faults" in result:
        raise RuntimeError(f"{mode}, {chart}, seed {seed}: {result['faults']}")
    return dict(map=chart, seed=seed, players=players, kinds=kinds, **result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent/"results/v4/benchmark.json")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("--workers must be positive")
    for name in TIERS:
        resolve_player(name)
    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(play, schedule(args.seed)):
            rows.append(row)
            print(f"{row['mode']} {row['map']} winner={row['winner']} scores={row['scores']}", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.output.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        tmp.write_text(json.dumps(dict(rules_version=4, games=rows), indent=2)+"\n", encoding="utf-8")
        tmp.replace(args.output)
    finally:
        tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
