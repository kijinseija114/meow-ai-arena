"""Mirrored strong-controller team trials for player-designed ships and their stock hulls."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
from itertools import product
import json
from pathlib import Path
from statistics import mean
from tempfile import NamedTemporaryFile

if __package__:
    from . import design, match
    from .design_benchmark import save
    from .extreme_fixtures import rosters
    from .fleet import HZ
    from .gun_team_fixtures import rosters as opponent_rosters
    from .gun_team_metrics import GunTeamMetrics
    from .simulation import MAPS
    from .team_v6_air import AirContributions
    from .team_v6_benchmark import BUDGET, SOURCES, STEP_MS, damage_shares
else:
    import design, match
    from design_benchmark import save
    from extreme_fixtures import rosters
    from fleet import HZ
    from gun_team_fixtures import rosters as opponent_rosters
    from gun_team_metrics import GunTeamMetrics
    from simulation import MAPS
    from team_v6_air import AirContributions
    from team_v6_benchmark import BUDGET, SOURCES, STEP_MS, damage_shares


HERE = Path(__file__).resolve().parent
OPPONENTS = ("mobile", "armored", "air")


def play(case, trial, opponent, exe):
    name, other, chart, seed, mirror = case
    team = int(mirror)
    i = 5*team
    ships = opponent + trial if mirror else trial + opponent
    sides = [other, name] if mirror else [name, other]
    record = GunTeamMetrics(ships, sides)
    air = AirContributions(ships)
    taken = Counter()
    surface_torps = Counter()
    launched = set()
    in_circle = 0
    first_entry = None
    max_flying = 0

    def observe(game):
        nonlocal in_circle, first_entry, max_flying
        ship = game.ships[i]
        if ship.hp > 0 and any((ship.x-p["x"])**2+(ship.y-p["y"])**2 <= p["radius"]**2 for p in game.points):
            in_circle += 1
            if first_entry is None:
                first_entry = game.tick
        max_flying = max(max_flying, sum(g.airborne for g in game.aviation.groups[i]))
        hits = Counter()
        for e in game.events:
            kind = e["type"]
            if kind == "launch" and e["owner"] == i:
                launched.add(e["id"])
            if kind in ("fire", "hit") and e["owner"] == i and e["kind"] == "torpedo" and "group" not in e:
                surface_torps[kind] += e.get("count", 1)
            if kind == "hit" and e["target"] == i:
                arm = "air_torpedo" if e["kind"] == "torpedo" and "group" in e else e["kind"]
                hits[arm] += e["damage"]
            if kind == "collision" and e["target"] == i:
                hits["friendly_collision" if game.teams[e["owner"]] == team else "enemy_collision"] += e["damage"]
        for arm, amount in damage_shares(hits, record.hp[i]-ship.hp):
            taken[arm] += amount
        record(game)
        air.observe(game)

    header, result = match.fleet_match(
        "team", [exe]*10, [q["hull"] for q in ships], chart, seed=seed, rules_version=6,
        budget=BUDGET, designs=[q["design"] for q in ships], step_ms=STEP_MS, on_tick=observe,
    )
    if (result.get("faults") or not record.finished or header["spend"] != [BUDGET]*2
            or header["designs"] != ships or header["capture_required"] != 400 or header["air_detection"] != 3000):
        raise RuntimeError(f"Invalid match {case}: {result}")
    air.finish(record.seats)
    focus = dict(record.seats[i], in_circle_s=in_circle/HZ, first_entry_s=None if first_entry is None else first_entry/HZ,
                 peak_airborne=max_flying, unique_squadrons_launched=len(launched),
                 incoming_hp={k:round(v, 6) for k, v in taken.items()},
                 ship_torps_fired=surface_torps["fire"], ship_torps_hit=surface_torps["hit"])
    if abs(sum(taken.values()) - (focus["max_hp"]-focus["hp"])) > 2e-5:
        raise RuntimeError(f"Focus damage ledger does not balance: {case}")
    return dict(design=name, opponent=other, map=chart, seed=seed, mirror=mirror,
                winner=result["winner"], reason=result["reason"], tick=result["tick"], points=result["scores"],
                teams=[{k:v for k,v in side.items() if k != "seats"} for side in record.teams], focus=focus)


def summarize(games):
    groups = defaultdict(list)
    for g in games:
        groups[g["design"]].append(g)
    result = {}
    for name, rows in groups.items():
        wins = Counter("draw" if r["winner"] == -1 else "win" if r["winner"] == int(r["mirror"]) else "loss" for r in rows)
        focused = [r["focus"] for r in rows]
        values = {k: round(mean(s[k] for s in focused), 3) for k in
                  ("gun_damage", "torpedo_damage", "bomb_damage", "surface_damage", "enemy_collision_damage",
                   "point_share", "in_circle_s", "kills", "hp", "unique_squadrons_launched", "peak_airborne")}
        result[name] = dict(games=len(rows), wins=wins["win"], losses=wins["loss"], draws=wins["draw"],
                            alive=sum(s["alive"] for s in focused),
                            team_points=round(mean(r["points"][int(r["mirror"])] for r in rows), 3),
                            focus_mean=values)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("positive workers required")
    candidates = rosters()
    adversaries = opponent_rosters(148)
    quotes = {k:[design.quote(s, 6).to_dict() for s in fleet] for k,fleet in
              {**candidates, **{k:adversaries[k] for k in OPPONENTS}}.items()}
    if any(len(fleet) != 5 or sum(q["price"] for q in fleet) != BUDGET for fleet in quotes.values()):
        raise ValueError("All teams must spend exactly 29943 on five ships")
    _, exe = match.resolve_player("strong")
    src = (*SOURCES, "extreme_fixtures.py", "extreme_team_benchmark.py", "gun_team_fixtures.py",
           "gun_team_metrics.py", "team_v6_air.py")
    meta = dict(rules=6, controller="strong", budget=BUDGET, maps=list(MAPS), seed=args.seed, opponents=OPPONENTS,
                exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                sources={s:hashlib.sha256((HERE/s).read_bytes()).hexdigest() for s in src})
    digest = hashlib.sha256(json.dumps([meta, quotes], sort_keys=True).encode()).hexdigest()
    cache = HERE/"build"/"extreme-teams"/digest
    cache.mkdir(exist_ok=True, parents=True)
    cases = list(product(candidates, OPPONENTS, MAPS, (args.seed,), (False, True)))
    games = {}
    with ProcessPoolExecutor(args.workers) as pool:
        futures = {}
        for case in cases:
            dest = cache/(hashlib.sha256(json.dumps(case).encode()).hexdigest()+".json")
            if dest.exists():
                games[case] = json.loads(dest.read_bytes())
            else:
                futures[pool.submit(play, case, quotes[case[0]], quotes[case[1]], exe)] = case, dest
        for job in as_completed(futures):
            case, dest = futures[job]
            games[case] = job.result()
            with NamedTemporaryFile("w", dir=cache, encoding="utf-8", delete=False) as f:
                json.dump(games[case], f)
            Path(f.name).replace(dest)
            print(f"{len(games)}/{len(cases)} {case}", flush=True)
    rows = [games[c] for c in cases]
    save(dict(meta=meta, rosters=quotes, summary=summarize(rows), games=rows), HERE/"results/v6/extreme-teams.json")


if __name__ == "__main__":
    main()
