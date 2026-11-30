"""Equal-budget, mirrored capture league for specialist and mixed flight decks."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from hashlib import sha256
from itertools import combinations, product
import json
from pathlib import Path
from statistics import mean

from . import design, match
from .design_benchmark import save
from .gun_team_metrics import GunTeamMetrics
from .simulation import HZ, MAPS
from .team_v6_air import AirContributions
from .team_v6_benchmark import BUDGET, SOURCES, STEP_MS
from .team_v6_solo import _roster


HERE = Path(__file__).resolve().parent
# Fixed DD, CL, CA, BB modules and systems. Share the flagship price difference
# evenly across the four escorts' compartments to the nearest shipyard credit.
COMPARTMENTS = {"fighter": (35.7, 42.7, 52.6, 66.3), "bomber": (14.5, 23.4, 34.7, 51.6),
                "torpedo": (12.5, 21.3, 32.7, 50.1)}


def rosters():
    mixed = _roster("cve")
    fleets = {"mixed": mixed, "surface": _roster("cl")}
    for role, compartments in COMPARTMENTS.items():
        fleet = _roster("cve")
        fleet[0]["modules"] = ["hangar_" + role] * 3
        for escort, amount in zip(fleet[1:], compartments):
            escort["compartments"] = amount
        fleets[role] = fleet
    result = {name: [design.quote(blue, 6).to_dict() for blue in ships] for name, ships in fleets.items()}
    for name, ships in result.items():
        if len(ships) != 5 or sum(s["price"] for s in ships) != BUDGET or any(s["hangar_roles"] for s in ships[1:]):
            raise ValueError(f"Invalid starting purchases for {name}")
        if name in COMPARTMENTS:
            delta = [s["price"] - o["price"] for s, o in zip(ships[1:], result["mixed"][1:])]
            if max(delta)-min(delta) > 1:
                raise ValueError(f"Unequal compartment compensation: {delta}")
    return result


def play(case, sides, exe):
    left, right, chart, seed, reverse = case
    names = (right, left) if reverse else (left, right)
    ordered = sides[1] + sides[0] if reverse else sides[0] + sides[1]
    totals = GunTeamMetrics(ordered, names)
    air = AirContributions(ordered)
    drops = [defaultdict(Counter) for _ in names]

    def observe(game):
        for ev in game.events:
            if ev["type"] == "hit" and "group" in ev:
                drops[game.teams[ev["owner"]]][ev["kind"]][game.kinds[ev["target"]]] += 1
        totals(game)
        air.observe(game)

    header, result = match.fleet_match("team", [exe]*10, [s["hull"] for s in ordered], chart,
                                       seed=seed, rules_version=6, budget=BUDGET, step_ms=STEP_MS,
                                       designs=[s["design"] for s in ordered], on_tick=observe)
    if (result.get("faults") or not totals.finished or header["spend"] != [BUDGET]*2
            or header["designs"] != ordered or header["capture_required"] != 400 or header["air_detection"] != 3000):
        raise RuntimeError(f"Incomplete, invalid or forfeited league fixture: {case}")
    air.finish(totals.seats)
    sides = []
    for i, t in enumerate(totals.teams):
        flagship = totals.seats[i*5]
        sides.append(dict(name=names[i], spend=header["spend"][i], score=result["scores"][i],
                          captures=t["captures"], scoring_seconds=t["scoring_seconds"],
                          gun_damage=t["gun_damage"], flagship_hp=flagship["hp"],
                          aviation=flagship["aviation"], air_hits_by_hull=dict(drops[i])))
    return dict(map=chart, seed=seed, reverse=reverse, teams=sides, reason=result["reason"],
                winner=result["winner"], duration=result["tick"]/HZ)


def summaries(rows):
    summary = defaultdict(list)
    for row in rows:
        for side, t in enumerate(row["teams"]):
            summary[t["name"]].append((t, row["teams"][1-side]["name"], row["winner"] == side,
                                       row["winner"] == -1))
    results = {}
    for name, games in summary.items():
        opponents = {}
        for other in sorted({r[1] for r in games}):
            selected = [r for r in games if r[1] == other]
            opponents[other] = dict(games=len(selected), wins=sum(r[2] for r in selected),
                                    draws=sum(r[3] for r in selected))
        teams = [r[0] for r in games]
        metrics = dict(score=mean(t["score"] for t in teams), captures=mean(t["captures"] for t in teams),
                       gun_hp=mean(t["gun_damage"] for t in teams))
        for metric in ("bomb", "torpedo"):
            metrics[metric+"_hp"] = mean(t["aviation"][metric]["damage"] for t in teams)
        metrics["fighter_aa_hp"] = mean(t["aviation"]["fighter_aa_damage"] for t in teams)
        metrics["air_only_spot_seconds"] = mean(t["aviation"]["air_only_spot_target_ticks"]/HZ for t in teams)
        metrics["planes_lost"] = mean(sum(t["aviation"]["losses"].values()) for t in teams)
        results[name] = dict(games=len(games), wins=sum(r[2] for r in games), draws=sum(r[3] for r in games),
                             opponents=opponents, means={k: round(v, 4) for k,v in metrics.items()})
    return results


def run(args):
    fleets = rosters()
    _, exe = match.resolve_player("strong")
    source_names = (*SOURCES, "team_v6_solo.py", "team_v6_air.py", "gun_team_metrics.py", Path(__file__).name)
    meta = dict(rules=6, budget=BUDGET, controller="strong", executable_sha256=sha256(exe.read_bytes()).hexdigest(),
                source_sha256={n: sha256((HERE/n).read_bytes()).hexdigest() for n in source_names})
    fingerprint = sha256(json.dumps([meta, fleets], sort_keys=True).encode()).hexdigest()
    cache = HERE/"build"/"air-wing-league"/fingerprint
    cache.mkdir(parents=True, exist_ok=True)
    cases = [(l,r,m,s,b) for m,s,(l,r),b in product(args.maps, args.seeds, combinations(fleets, 2), (False,True))]
    rows = {}
    with ProcessPoolExecutor(args.workers) as pool:
        pending = {}
        for case in cases:
            path = cache/("-".join(map(str,case))+".json")
            if path.exists():
                rows[case] = json.loads(path.read_bytes())
            else:
                job = pool.submit(play, case, [fleets[case[0]],fleets[case[1]]], exe)
                pending[job] = case, path
        for job in as_completed(pending):
            case,path = pending[job]
            rows[case] = job.result()
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows[case], separators=(",", ":")), encoding="utf-8")
            tmp.replace(path)
            print(f"{len(rows)}/{len(cases)} {case}", flush=True)
    games = [rows[c] for c in cases]
    save(dict(meta=dict(meta, maps=args.maps, seeds=args.seeds), rosters=fleets,
              summary=summaries(games), games=games), args.output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maps", nargs="+", choices=MAPS, default=list(MAPS))
    parser.add_argument("--seeds", nargs="+", type=int, default=[7])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--output", type=Path, default=HERE/"results/v6/air-wing-league.json")
    args = parser.parse_args()
    if args.workers < 1 or len(set(args.maps)) != len(args.maps) or len(set(args.seeds)) != len(args.seeds):
        parser.error("Maps and seeds must be unique and workers positive.")
    run(args)
