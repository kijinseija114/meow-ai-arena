"""Mirrored V6 capture matches for five armor levels on the same 18-barrel battleship."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import design, match
from .armor_breakpoint_fixtures import trial_rosters
from .armor_breakpoint_hits import ArmorHits
from .armor_breakpoint_opponents import opponent_rosters
from .design_benchmark import save
from .gun_team_metrics import GunTeamMetrics
from .simulation import MAPS
from .team_v6_benchmark import BUDGET, SOURCES, STEP_MS


HERE = Path(__file__).resolve().parent
ARMOR = (5, 6, 7, 8, 10)
OPPONENTS = ("medium", "heavy_torpedo")


def purchases():
    trials, opponents = trial_rosters(), opponent_rosters()
    if set(trials) != set(ARMOR) or set(opponents) != set(OPPONENTS):
        raise ValueError("Unexpected trial armor levels or opponent lineups")
    ref = trials[10]
    original = json.loads((HERE / "designs/叠甲.json").read_text(encoding="utf-8-sig"))
    if ref[0] != original or original["modules"] != ["heavy3"] * 6:
        raise ValueError("The reference flagship must be the submitted 18-barrel design")
    for armor, ships in trials.items():
        if ships[0] != dict(original, armor=armor):
            raise ValueError(f"Flagship equipment differs at armor {armor}")
        for ship, escort in zip(ships[1:], ref[1:]):
            if ship != dict(escort, compartments=ship["compartments"]) or ship["compartments"] < escort["compartments"]:
                raise ValueError(f"Escort purchase differs from the compartment-only refund at armor {armor}")
    fleets = {key: [design.quote(b, 6).to_dict() for b in ships]
              for key, ships in {**trials, **opponents}.items()}
    for key, ships in fleets.items():
        if len(ships) != 5 or sum(q["price"] for q in ships) != BUDGET:
            raise ValueError(f"Each side must field five ships costing exactly {BUDGET}: {key}")
    for key, allowed in (("medium", {"medium"}), ("heavy_torpedo", {"heavy", "torpedo"})):
        ships = fleets[key]
        if {m["kind"] for q in ships for m in q["mounts"]} != allowed or any(q["hangar_roles"] for q in ships):
            raise ValueError(f"Unexpected weapons on opponent {key}")
    return fleets


def play(case, trial, opponent, exe):
    armor, other, chart, seed, mirror = case
    team = int(mirror)
    focus = 5 * team
    name = f"armor_{armor}"
    ships = opponent + trial if mirror else trial + opponent
    sides = [other, name] if mirror else [name, other]
    totals = GunTeamMetrics(ships, sides)
    hits = ArmorHits(focus)

    def observe(game):
        hits(game)
        totals(game)

    header, result = match.fleet_match(
        "team", [exe] * 10, [q["hull"] for q in ships], chart,
        seed=seed, rules_version=6, budget=BUDGET, designs=[q["design"] for q in ships],
        step_ms=STEP_MS, on_tick=observe,
    )
    if (result.get("faults") or not totals.finished or header["spend"] != [BUDGET, BUDGET]
            or header["designs"] != ships or header["capture_required"] != 400
            or header["air_detection"] != 3000 or [t["points"] for t in totals.teams] != result["scores"]):
        raise RuntimeError(f"Admission, scoring, or controller mismatch in {case}: {result}")
    ledger = hits.finish()
    flagship = totals.seats[focus]
    incoming = sum(b["actual_hp"] for b in ledger["incoming"].values())
    outgoing = sum(b["actual_hp"] for b in ledger["outgoing"].values())
    if abs(incoming - flagship["max_hp"] + flagship["hp"]) > 1e-4 or abs(outgoing - flagship["gun_damage"]) > 1e-4:
        raise RuntimeError(f"Independent HP ledgers disagree for {case}")
    return dict(armor=armor, opponent=other, map=chart, seed=seed, mirror=mirror, flagship_seat=focus,
                spend=header["spend"], winner=result["winner"], reason=result["reason"], tick=result["tick"],
                points=result["scores"], hits=ledger, teams=totals.teams)


def run(args):
    fleets = purchases()
    _, exe = match.resolve_player("strong")
    sources = (*SOURCES, "gun_team_metrics.py", "gun_team_fixtures.py", "extreme_fixtures.py",
               "designs/叠甲.json", "armor_breakpoint_fixtures.py", "armor_breakpoint_hits.py",
               "armor_breakpoint_opponents.py", "armor_breakpoint_benchmark.py")
    meta = dict(rules=6, budget=BUDGET, armor=ARMOR, opponents=OPPONENTS, maps=list(MAPS), seeds=args.seeds,
                controller="strong", executable_sha256=sha256(exe.read_bytes()).hexdigest(),
                source_sha256={n: sha256((HERE/n).read_bytes()).hexdigest() for n in sources})
    fingerprint = sha256(json.dumps([meta, list(fleets.items())], sort_keys=True).encode()).hexdigest()
    cache = HERE / "build" / "armor-breakpoints" / fingerprint
    cache.mkdir(parents=True, exist_ok=True)
    # Finish all armor levels on each opponent before varying the map/seed again.
    cases = [(a, o, m, s, side) for m, s, o, a, side in product(MAPS, args.seeds, OPPONENTS, ARMOR, (False, True))]
    games = {}
    with ProcessPoolExecutor(args.workers) as pool:
        futures = {}
        for case in cases:
            path = cache / ("-".join(map(str, case)) + ".json")
            if path.exists():
                games[case] = json.loads(path.read_bytes())
            else:
                job = pool.submit(play, case, fleets[case[0]], fleets[case[1]], exe)
                futures[job] = case, path
        for job in as_completed(futures):
            case, path = futures[job]
            games[case] = job.result()
            with NamedTemporaryFile(dir=cache, mode="w", encoding="utf-8", delete=False) as stream:
                json.dump(games[case], stream, separators=(",", ":"))
            Path(stream.name).replace(path)
            print(f"{len(games)}/{len(cases)} {case}", flush=True)
    save(dict(meta=meta, rosters=fleets, games=[games[c] for c in cases]), args.output)
    print(args.output.resolve())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, nargs="+", default=[7, 31])
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--output", type=Path, default=HERE/"results/v6/armor-breakpoints.json")
    args = parser.parse_args()
    if args.workers < 1 or len(set(args.seeds)) != len(args.seeds):
        parser.error("Use positive workers and distinct seeds")
    run(args)
