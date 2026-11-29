"""Measure the DD/CL/BB counter cycle in mirrored, independently controlled FFA duels."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import hashlib
from itertools import product
import math
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
PAIRS = {"cl-dd": ("cl", "dd"), "bb-cl": ("bb", "cl"), "dd-bb": ("dd", "bb")}
SOURCES = ("design.py", "simulation.py", "fleet.py", "weapons.py", "aviation.py",
           "protocol.py", "match.py", "build.py", "strong.cpp", "baseline.cpp", "warship.hpp")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class DuelEvents:
    """Read the normal referee at each tick and reconcile HP debits and projectile counts."""
    def __init__(self):
        self.weapons = [defaultdict(Counter), defaultdict(Counter)]
        self.storm = [0.0, 0.0]
        self.collision = [0.0, 0.0]
        self.sunk = [None, None]
        self.launch = {}
        self.ap_distance = {}
        self.next_shot = 0
        self.hp = None
        self.minimum_distance = math.inf
        self.close_ticks = 0
        self.torpedo_hit_ranges = [[], []]

    def __call__(self, game):
        if self.hp is None:
            self.hp = [ship.max_hp for ship in game.ships]
        a, b = game.ships
        distance = math.hypot(a.x-b.x, a.y-b.y)
        self.minimum_distance = min(self.minimum_distance, distance)
        self.close_ticks += distance <= 6000
        hits = [[], []]
        weather = [0.0, 0.0]
        collisions = [0.0, 0.0]
        for event in game.events:
            kind = event["type"]
            if kind == "storm":
                weather[event["target"]] += event["damage"]
            elif kind == "collision":
                collisions[event["target"]] += event["damage"]
            elif kind == "sink":
                self.sunk[event["target"]] = event["cause"]
            elif kind in ("fire", "hit", "splash"):
                seat = event["owner"]
                group = self.weapons[seat][event["kind"] + "_" + event["ammo"]]
                if kind == "fire":
                    target = game.ships[1-seat]
                    launch_range = math.hypot(event["x"]-target.prev_x, event["y"]-target.prev_y)
                    count = event["count"]
                    group["fired"] += count
                    group["launch_range_m_sum"] += count * launch_range
                    for shot_id in range(self.next_shot, self.next_shot + count):
                        self.launch[shot_id] = launch_range
                    self.next_shot += count
                else:
                    launch_range = self.launch.pop(event["id"])
                    if kind == "splash":
                        group["miss"] += 1
                        continue
                    group["hit"] += 1
                    group["nominal_damage"] += event["damage"]
                    group["hit_launch_range_m_sum"] += launch_range
                    if event["ammo"] == "AP":
                        mount = game.arsenal.racks[seat][event["weapon"]][0]
                        # A shell launched and landed within this single tick cannot reach a falloff step.
                        travelled = self.ap_distance.get(event["id"], 0)
                        falloff = math.floor(travelled * 10 / (3 * mount.range))
                        power = mount.ap - falloff
                        armor = game.ships[event["target"]].armor
                        group["falloff_loss"] += falloff
                        if power > getattr(mount, "overpen_ratio", 5) * armor:
                            group["overpenetrations"] += 1
                            group["overpen_loss"] += power - event["damage"]
                        else:
                            group["armor_absorbed"] += power - event["damage"]
                    elif event["ammo"] == "HE":
                        if event["kind"] == "bomb":
                            # Defer rule imports until --game-dir has selected the referee.
                            if __package__:
                                from .weapons import BOMB as gun
                            else:
                                from weapons import BOMB as gun
                        else:
                            gun = game.arsenal.racks[seat][event["weapon"]][0]
                        group["armor_absorbed"] += gun.he - event["damage"]
                    else:
                        self.torpedo_hit_ranges[seat].append(round(launch_range))
                    hits[event["target"]].append((group, event["damage"]))
        for target, ship in enumerate(game.ships):
            loss = self.hp[target] - ship.hp
            self.storm[target] += weather[target]
            combat_loss = max(0, loss - weather[target])
            nominal = sum(damage for _, damage in hits[target]) + collisions[target]
            if not math.isclose(combat_loss, min(self.hp[target], nominal), abs_tol=2e-6):
                raise RuntimeError(f"Unaccounted hull damage at tick {game.tick}: {loss}, {weather}, {nominal}")
            if nominal:
                for group, damage in hits[target]:
                    group["hp_removed"] += combat_loss * damage / nominal
                self.collision[target] += combat_loss * collisions[target] / nominal
            self.hp[target] = ship.hp
        self.ap_distance = {s.id:s.distance for s in game.arsenal.shots if s.ammo == "AP"}
        if game.result is not None:
            for shot in game.arsenal.shots:
                group = self.weapons[shot.owner][shot.weapon.kind + "_" + shot.ammo]
                group["pending"] += 1
            if set(self.launch) != {s.id for s in game.arsenal.shots}:
                raise RuntimeError("Missing projectile event")
            for groups in self.weapons:
                for stats in groups.values():
                    if stats["fired"] != stats["miss"] + stats["hit"] + stats["pending"]:
                        raise RuntimeError("Unreconciled shot count")


def use_rules(game_dir):
    sys.path.insert(0, str(game_dir))


def run(case):
    from match import fleet_match
    key, chart, seed, mirror, binary, budget = case
    kinds = PAIRS[key][::-1] if mirror else PAIRS[key]
    events = DuelEvents()
    _, result = fleet_match("ffa", [binary, binary], kinds, chart, seed=seed, rules_version=6,
                            budget=budget, hit_scale=1.0, step_ms=2000, on_tick=events)
    if result.get("faults") or events.hp is None:
        raise RuntimeError(f"Invalid match: {case}, {result}")
    weapons = [{k:{f:round(n,4) for f,n in v.items()} for k,v in groups.items()} for groups in events.weapons]
    return dict(pair=key, map=chart, seed=seed, mirror=mirror, kinds=kinds, weapons=weapons,
                torpedo_hit_launch_m=events.torpedo_hit_ranges, min_distance_m=round(events.minimum_distance),
                ticks_within_6km=events.close_ticks, storm_taken=[round(s,4) for s in events.storm],
                collision_taken=[round(s,4) for s in events.collision],
                hp=events.hp, sunk=events.sunk, **result)


def summarize(rows):
    summary = {}
    for pair in dict.fromkeys(g["pair"] for g in rows):
        games = [g for g in rows if g["pair"] == pair]
        wins = Counter()
        by_map = defaultdict(Counter)
        ships = {}
        for game in games:
            winner = "draw" if game["winner"] < 0 else game["kinds"][game["winner"]]
            wins[winner] += 1
            by_map[game["map"]][winner] += 1
            for seat, hull in enumerate(game["kinds"]):
                ship = ships.setdefault(hull, dict(weapons=defaultdict(Counter), storm_taken=0.0, collision_taken=0.0,
                                                    sunk=Counter(), torpedo_hit_launch_m=[]))
                for arm, counts in game["weapons"][seat].items():
                    ship["weapons"][arm].update(counts)
                ship["storm_taken"] += game["storm_taken"][seat]
                if "collision_taken" in game:
                    ship["collision_taken"] += game["collision_taken"][seat]
                ship["sunk"][game["sunk"][seat] or "alive"] += 1
                ship["torpedo_hit_launch_m"].extend(game["torpedo_hit_launch_m"][seat])
        summary[pair] = dict(games=len(games), wins=wins, by_map=by_map, ships=ships)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game-dir", type=Path, default=HERE, help="warship directory of the referee revision")
    parser.add_argument("--player", default="strong", help="strong trainer or an explicit frozen executable")
    parser.add_argument("--pairs", nargs="+", choices=PAIRS, default=list(PAIRS))
    parser.add_argument("--maps", nargs="+", default=["strait","atoll","narrows"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[7,31,17,73])
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    game_dir = args.game_dir.resolve()
    if args.workers < 1 or any(len(x)!=len(set(x)) for x in (args.maps,args.seeds,args.pairs)):
        parser.error("Use positive workers and distinct maps, seeds and matchups")
    use_rules(game_dir)
    from design import catalog
    from design_benchmark import save
    from match import resolve_player
    from simulation import MAPS
    if set(args.maps) - MAPS.keys():
        parser.error(f"Unknown map. Choose from {list(MAPS)}")
    quotes = catalog(6)
    budget = quotes["budgets"]["ffa"]
    _, binary = resolve_player(args.player)
    hashes = {name:digest(game_dir/name) for name in SOURCES}
    cases = [(*c,binary,budget) for c in product(args.pairs,args.maps,args.seeds,(False,True))]
    rows = []
    with ProcessPoolExecutor(args.workers, initializer=use_rules, initargs=(game_dir,)) as pool:
        for i,row in enumerate(pool.map(run,cases),1):
            rows.append(row)
            if i % 6 == 0 or i == len(cases):
                print(f"{i}/{len(cases)} {row['pair']}", flush=True)
    if hashes != {name:digest(game_dir/name) for name in SOURCES}:
        raise RuntimeError("Source changed during the experiment. Run against a frozen revision.")
    summary = summarize(rows)
    save(dict(source_sha256=hashes, binary_sha256=digest(binary), rules_version=6, budget=budget,
              maps=args.maps, seeds=args.seeds, pairs=args.pairs, hit_scale=1.0, summary=summary, games=rows),
         args.output)
    print({k:v["wins"] for k,v in summary.items()}, flush=True)


if __name__ == "__main__":
    main()
