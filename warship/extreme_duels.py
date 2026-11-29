"""Run the six submitted V6 designs through mirrored two-seat strong-controller duels."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
import json
from pathlib import Path

if __package__:
    from . import design, match
    from .counter_benchmark import DuelEvents, SOURCES, digest
    from .design_benchmark import save
    from .simulation import HZ, MAPS
else:
    import design
    import match
    from counter_benchmark import DuelEvents, SOURCES, digest
    from design_benchmark import save
    from simulation import HZ, MAPS


HERE = Path(__file__).resolve().parent
ENTRIES = ("叠甲", "龟", "你跑不过我信不信", "我顶死你", "平均cv玩家", "风筝")


class Record(DuelEvents):
    def __init__(self):
        super().__init__()
        self.launches = [Counter(), Counter()]
        self.landings = [0, 0]
        self.contacts = [0, 0]
        self.first_contact = [None, None]
        self.platform = {}

    def __call__(self, game):
        super().__call__(game)
        for i in (0, 1):
            if game.visible[i][1-i]:
                self.contacts[i] += 1
                if self.first_contact[i] is None:
                    self.first_contact[i] = game.tick
        for e in game.events:
            if e["type"] == "launch":
                self.launches[e["owner"]][e["kind"]] += 1
            elif e["type"] == "land":
                self.landings[e["owner"]] += 1
            elif e["type"] == "fire":
                key = e["owner"], e["kind"] + "_" + e["ammo"]
                origin = "air" if e.get("group", -1) >= 0 else "surface"
                if self.platform.setdefault(key, origin) != origin:
                    raise ValueError("This duel design mixes air and surface weapons of the same type")

    def seats(self, names):
        seats = []
        for i, name in enumerate(names):
            weapons = {}
            damage = dict(gun=0.0, torpedo=0.0, air=0.0, collision=self.collision[1-i])
            for key, stats in self.weapons[i].items():
                origin = self.platform[i, key]
                category = "air" if origin == "air" else ("torpedo" if key.startswith("torpedo_") else "gun")
                damage[category] += stats["hp_removed"]
                weapons[key] = dict(platform=origin, fired=stats["fired"], hits=stats["hit"],
                                    misses=stats["miss"], pending=stats["pending"],
                                    actual_hp=round(stats["hp_removed"], 6))
            seats.append(dict(name=name, hp=round(self.hp[i], 6),
                              inflicted={k: round(v, 6) for k, v in damage.items()},
                              storm_taken=round(self.storm[i], 6), collision_taken=round(self.collision[i], 6),
                              sunk=self.sunk[i], launches=self.launches[i], landings=self.landings[i],
                              first_contact_tick=self.first_contact[i], visible_seconds=self.contacts[i]/HZ,
                              weapons=weapons))
        return seats


def play(case):
    exe, pair, designs, mirror, chart, seed, budget = case
    names = list(reversed(pair)) if mirror else list(pair)
    ships = [designs[k] for k in names]
    events = Record()
    header, result = match.fleet_match("ffa", [exe]*2, [s["hull"] for s in ships], chart,
                                       rules_version=6, seed=seed, budget=budget,
                                       designs=ships, on_tick=events, step_ms=2000)
    if result.get("faults"):
        raise RuntimeError(f"{pair}, mirror={mirror}: {result['faults']}")
    seats = events.seats(names)
    for i, seat in enumerate(seats):
        loss = header["designs"][i]["stats"]["hp"] - seat["hp"]
        accounted = sum(seats[1-i]["inflicted"].values()) + seat["storm_taken"]
        if abs(loss-accounted) > .001:
            raise RuntimeError(f"Unaccounted HP: {loss} vs {accounted}")
    return dict(pair=pair, mirror=mirror, map=chart, seed=seed, budget=budget,
                spend=header["spend"], seats=seats, min_distance_m=round(events.minimum_distance),
                within_6km_seconds=events.close_ticks/HZ, **result)


def inputs():
    designs = {name: json.loads((HERE/"designs"/(name+".json")).read_text(encoding="utf-8-sig"))
               for name in ENTRIES}
    pairs = []
    for name in ENTRIES:
        for hull in dict.fromkeys(("dd", "cl", "bb", designs[name]["hull"])):
            ref = hull.upper()
            designs[ref] = design.preset_design(hull, 6)
            pairs.append((name, ref))
    pairs.extend(combinations(ENTRIES, 2))
    return designs, pairs


def summarize(games):
    totals = defaultdict(dict)
    for g in games:
        for i, seat in enumerate(g["seats"]):
            name, opp = seat["name"], g["seats"][1-i]["name"]
            row = totals[name].setdefault(opp, Counter())
            row["games"] += 1
            row["wins"] += g["winner"] == i
            row["draws"] += g["winner"] < 0
            row["storm_taken"] += seat["storm_taken"]
            row["launches"] += sum(seat["launches"].values())
            row.update(seat["inflicted"])
    return {k: {o: {m: round(v, 6) for m, v in t.items()} for o, t in opp.items()}
            for k, opp in totals.items()}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--maps", nargs="+", choices=MAPS, default=["strait"])
    cli.add_argument("--seed", type=int, default=7)
    cli.add_argument("--workers", type=int, default=2)
    cli.add_argument("--output", type=Path, default=HERE/"results/v6/extreme-duels.json")
    args = cli.parse_args()
    if args.workers < 1 or len(set(args.maps)) != len(args.maps):
        cli.error("Use positive workers and distinct maps")
    designs, pairs = inputs()
    quotes = {k: design.quote(raw, 6).to_dict() for k, raw in designs.items()}
    default = design.catalog(6)["budgets"]["ffa"]
    _, exe = match.resolve_player("strong")
    cases = []
    for pair in pairs:
        budget = max(default, *(quotes[k]["price"] for k in pair))
        for chart in args.maps:
            for mirror in (False, True):
                cases.append((exe, pair, {k: designs[k] for k in pair}, mirror, chart, args.seed, budget))
    games = []
    with ProcessPoolExecutor(args.workers) as pool:
        for i, game in enumerate(pool.map(play, cases), 1):
            games.append(game)
            if i % 4 == 0 or i == len(cases):
                print(f"{i}/{len(cases)}", flush=True)
    source_files = [*SOURCES, "counter_benchmark.py", "extreme_duels.py"]
    provenance = {k: digest(HERE/k) for k in source_files}
    provenance.update({"designs/"+k+".json": digest(HERE/"designs"/(k+".json")) for k in ENTRIES})
    save(dict(meta=dict(edition=6, modes=["ffa"], official_budget=default, maps=args.maps,
                        seed=args.seed, controller="strong", executable_sha256=digest(exe),
                        source_sha256=provenance), quotes=quotes, summary=summarize(games), games=games),
         args.output)
    print(f"Wrote {len(games)} games to {args.output}")


if __name__ == "__main__":
    main()
