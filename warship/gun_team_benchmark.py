"""Run mirrored, equal-budget V6 fleet trials at both twin light-gun prices."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
from itertools import product
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

if __package__:
    from . import design, match
    from .design_benchmark import save
    from .gun_team_fixtures import light2_price, rosters
    from .gun_team_metrics import GunTeamMetrics
    from .simulation import MAPS
    from .team_v6_benchmark import BUDGET, SOURCES, STEP_MS
else:
    import design
    import match
    from design_benchmark import save
    from gun_team_fixtures import light2_price, rosters
    from gun_team_metrics import GunTeamMetrics
    from simulation import MAPS
    from team_v6_benchmark import BUDGET, SOURCES, STEP_MS


HERE = Path(__file__).resolve().parent
PRICES = (148, 165)
LINEUPS = {"light": "stack", "mixed": "mixed"}
OPPONENTS = ("mobile", "armored", "air")


def prepare_rosters():
    """Freeze all purchases before play. Each unexposed control must be identical."""
    catalogs = {}
    for price in PRICES:
        with light2_price(price):
            catalogs[price] = {
                key: [design.quote(ship, 6).to_dict() for ship in fleet]
                for key, fleet in rosters(price).items()
            }
            for key, quotes in catalogs[price].items():
                if len(quotes) != 5 or sum(q["price"] for q in quotes) != BUDGET:
                    raise ValueError(f"{key} at {price} must field five ships for {BUDGET}")
    for key in ("mixed", *OPPONENTS):
        if catalogs[148][key] != catalogs[165][key]:
            raise ValueError(f"Control fleet {key} changed with light2 price")
    return catalogs


def play(case, expected, exe):
    price, lineup, opponent, chart, seed, mirror = case
    sides = [opponent, lineup] if mirror else [lineup, opponent]
    ordered = list(reversed(expected)) if mirror else expected
    ships = ordered[0] + ordered[1]
    blueprints = [q["design"] for q in ships]
    record = GunTeamMetrics(ships, sides)
    with light2_price(price):
        header, result = match.fleet_match(
            "team", [exe]*10, [b["hull"] for b in blueprints], chart, seed=seed,
            rules_version=6, budget=BUDGET, designs=blueprints, step_ms=STEP_MS, on_tick=record,
        )
    if result.get("faults"):
        raise RuntimeError(f"{case}: controller fault {result['faults']}")
    if (header["designs"] != ships or header["spend"] != [BUDGET, BUDGET] or
            header["capture_required"] != 400 or header["air_detection"] != 3000):
        raise RuntimeError(f"{case}: admitted designs, budgets or rules differ from the experiment")
    if [team["points"] for team in record.teams] != result["scores"]:
        raise RuntimeError(f"{case}: recorded control points differ from the referee")
    return dict(price=price, lineup=lineup, opponent=opponent, map=chart, seed=seed, mirror=mirror,
                teams=record.teams, spend=header["spend"], winner=result["winner"], reason=result["reason"],
                tick=result["tick"])


def run(args):
    catalogs = prepare_rosters()
    _, exe = match.resolve_player("strong")
    cases = list(product(PRICES, LINEUPS, OPPONENTS, args.maps, args.seeds, (False, True)))
    names = (*SOURCES, "gun_team_fixtures.py", "gun_team_metrics.py", "gun_team_benchmark.py", "gun_team_summary.py")
    meta = dict(budget=BUDGET, rules=6, capture_ticks=400, aircraft_ship_sight_m=1000,
                controller="strong", executable_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                source_sha256={n: hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in names},
                prices=PRICES, maps=args.maps, seeds=args.seeds, step_ms=STEP_MS)
    # Keep completed games if a worker or the machine stops during a long series.
    # Rules, fixtures and executable are part of the key; a change starts a clean series.
    fingerprint = hashlib.sha256(json.dumps(meta, sort_keys=True).encode()).hexdigest()
    cache = HERE/"build"/"gun-team"/fingerprint
    cache.mkdir(parents=True, exist_ok=True)
    games = {}
    with ProcessPoolExecutor(args.workers) as pool:
        futures = {}
        for case in cases:
            cached = cache/("-".join(map(str, case)) + ".json")
            if cached.exists():
                games[case] = json.loads(cached.read_bytes())
                continue
            price, lineup, opponent, *_ = case
            expected = [catalogs[price][LINEUPS[lineup]], catalogs[price][opponent]]
            futures[pool.submit(play, case, expected, exe)] = case, cached
        for future in as_completed(futures):
            case, cached = futures[future]
            games[case] = future.result()
            with NamedTemporaryFile("w", dir=cache, delete=False, encoding="utf-8") as temp:
                json.dump(games[case], temp, separators=(",", ":"))
            Path(temp.name).replace(cached)
            print(f"{len(games)}/{len(cases)} {case}: {games[case]['winner']} {games[case]['reason']}", flush=True)
    if __package__:
        from .gun_team_summary import summarize
    else:
        from gun_team_summary import summarize
    rows = [games[case] for case in cases]
    save(dict(meta=meta, rosters=catalogs, summary=summarize(rows), games=rows), args.output)
    print(args.output.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maps", nargs="+", choices=MAPS, default=list(MAPS))
    parser.add_argument("--seeds", nargs="+", type=int, default=[7, 31])
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--output", type=Path, default=HERE/"results/v6/twin-light-team.json")
    args = parser.parse_args()
    if args.workers < 1 or any(len(seq) != len(set(seq)) for seq in (args.maps, args.seeds)):
        parser.error("Use positive workers, distinct maps and distinct seeds")
    run(args)
