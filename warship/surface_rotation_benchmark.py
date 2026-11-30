"""Mirrored round robin for four full-budget surface doctrines on the expanded V6 rotation."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
from itertools import combinations
from pathlib import Path

from .armor_breakpoint_fixtures import trial_rosters
from .armor_breakpoint_hits import ArmorHits
from .armor_breakpoint_opponents import opponent_rosters
from .design import quote
from .design_benchmark import save
from .gun_team_fixtures import candidate
from .gun_team_metrics import GunTeamMetrics
from .match import fleet_match, resolve_player
from .simulation import MAPS
from .team_v6_benchmark import BUDGET, HERE, SOURCES, STEP_MS
from .team_v6_solo import _roster
from .weapons import V6_HE_FLOOR


def rosters(air_reference=False):
    designs = dict(armor6=trial_rosters()[6], **opponent_rosters(), light_stack=candidate(True, 148))
    if air_reference:
        designs["air_reference"] = _roster("cl")
    fleets = {key: [quote(b, 6).to_dict() for b in ships] for key, ships in designs.items()}
    for name, ships in fleets.items():
        if (len(ships) != 5 or sum(q["price"] for q in ships) != BUDGET
                or any(q["hangar_roles"] or q["hull"] in ("cv", "cve") for q in ships)):
            raise ValueError(f"Invalid surface fleet {name}")
    return fleets


def play(chart, sides, seed, ships, exe):
    metrics = GunTeamMetrics(ships, sides)
    armor = ArmorHits(5 * sides.index("armor6")) if "armor6" in sides else None

    def observe(game):
        metrics(game)
        if armor:
            armor(game)

    header, terminal = fleet_match("team", [exe]*10, [q["hull"] for q in ships], chart,
                                  rules_version=6, seed=seed, budget=BUDGET, step_ms=STEP_MS,
                                  designs=[q["design"] for q in ships], on_tick=observe)
    if (terminal.get("faults") or not metrics.finished or header["designs"] != ships
            or header["spend"] != [BUDGET, BUDGET]
            or terminal["scores"] != [team["points"] for team in metrics.teams]):
        raise RuntimeError(f"Incomplete match on {chart} for {sides}: {terminal}")
    row = dict(map=chart, seed=seed, sides=sides, spend=header["spend"], tick=terminal["tick"],
               winner=terminal["winner"], reason=terminal["reason"], teams=metrics.teams)
    if armor:
        row["flagship"] = armor.finish()
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maps", choices=MAPS, nargs="+", default=["strait", "fjord", "skerries"])
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--air-reference", action="store_true",
                        help="Only play the air-wing league's all-surface reference against the four original teams")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.workers < 1 or len(set(args.maps)) != len(args.maps):
        parser.error("Use positive workers and distinct maps")
    fleets = rosters(args.air_reference)
    _, exe = resolve_player("strong")
    sources = (*SOURCES, "armor_breakpoint_fixtures.py", "armor_breakpoint_hits.py",
               "armor_breakpoint_opponents.py", "gun_team_fixtures.py", "gun_team_metrics.py",
               "extreme_fixtures.py", "designs/叠甲.json", "surface_rotation_benchmark.py", "team_v6_solo.py")
    meta = dict(budget=BUDGET, rules=6, seed=args.seed, maps=args.maps, he_floor=V6_HE_FLOOR,
                controller="strong", executable_sha256=sha256(exe.read_bytes()).hexdigest(),
                sources={s: sha256((HERE/s).read_bytes()).hexdigest() for s in sources})
    games = {}
    with ProcessPoolExecutor(args.workers) as pool:
        jobs = {}
        for a, b in combinations(fleets, 2):
            if args.air_reference and "air_reference" not in (a, b):
                continue
            for chart in args.maps:
                for blue, orange in ((a, b), (b, a)):
                    case = chart, blue, orange
                    jobs[pool.submit(play, chart, [blue, orange], args.seed, fleets[blue]+fleets[orange], exe)] = case
        for job in as_completed(jobs):
            case = jobs[job]
            games[case] = job.result()
            print(f"{len(games)}/{len(jobs)} {case} {games[case]['reason']}", flush=True)
    default_name = "surface-rotation-reference.json" if args.air_reference else "surface-rotation.json"
    output = args.output or HERE/"results/v6"/default_name
    save(dict(meta=meta, rosters=fleets, games=[games[k] for k in sorted(games)]), output)
    print(output)


if __name__ == "__main__":
    main()
