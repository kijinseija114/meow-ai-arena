"""Mirrored V6 five-ship team trials with ten independent strong C++ controllers."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import hashlib
from importlib import import_module
import math
import multiprocessing
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import design, match
    from .design_benchmark import save
    from .simulation import MAPS
else:
    import design
    import match
    from design_benchmark import save
    from simulation import MAPS


HERE = Path(__file__).resolve().parent
BUDGET = 29_943
FRAME_PRICES = {3455: 475, 3800: 820}
STEP_MS = 2000
SUITES = ("light", "heavy")
SOURCES = ("team_v6_benchmark.py", "design_benchmark.py", "design.py", "fleet.py", "aviation.py",
           "simulation.py", "weapons.py", "match.py", "protocol.py", "build.py", "warship.hpp",
           "baseline.cpp", "strong.cpp")


def price_table(price):
    """Local to this worker and reverted after each case, including failed matches."""
    frame = replace(design.FRAMES_V6["cl"], price=FRAME_PRICES[price])
    return patch.dict(design.FRAMES_V6, {"cl": frame})


def verify_quotes(blueprints, reference, price):
    expected = [design.quote(raw, 6).to_dict() for raw in blueprints]
    for original, actual in zip(reference, expected):
        extra = price - 3455 if original["hull"] == "cl" else 0
        adjusted = dict(original, price=original["price"]+extra,
                        prices=dict(original["prices"], frame=original["prices"]["frame"]+extra))
        if actual != adjusted:
            raise RuntimeError("CL price changed a combat parameter or an unrelated purchase")
    spend = [sum(q["price"] for q in expected[i:i+5]) for i in (0, 5)]
    if max(spend) > BUDGET or design.quote(design.preset_design("cl", 6), 6).price != price:
        raise ValueError(f"Illegal fixture: CL {price}, team costs {spend}, cap {BUDGET}")
    return expected, spend


def sdk_economy(expected, spend, hit_scale):
    """The public V6 SDK reads this suffix after spawns, islands and objectives."""
    tokens = [3, BUDGET, 2, *spend, hit_scale]
    for q in expected:
        s, b = q["stats"], q["design"]
        tokens += [q["name"].encode("utf-8").hex(), q["price"], q["mass"], q["weapon_mass"]]
        tokens.extend(s[k] for k in ("hp","armor","cruise","throttle_rate","rudder_rate","drive","mass","turn_rate"))
        tokens += [max((m["range"] for m in q["mounts"] if m["kind"] != "torpedo"), default=0),
                   max((m["range"] for m in q["mounts"] if m["kind"] == "torpedo"), default=0),
                   len(q["hangar_roles"])]
        tokens.extend(b[k] for k in ("power","integration","radar","control","compartments"))
        tokens += [len(b["modules"]), *b["modules"],
                   q["weapon_share"], q["fire_rate_factor"], q["structure_factor"]]
    return (" " + " ".join(map(str, tokens)) + "\n").encode("ascii")


def distribute(potential, actual, seats, field):
    """Attribute the HP actually removed in this simultaneous damage batch."""
    total = sum(potential.values())
    if actual < -1e-6 or actual > total + 2e-5:
        raise RuntimeError(f"Inconsistent {field} damage events: {actual} vs {total}")
    if total > 0:
        for owner, damage in potential.items():
            seats[owner][field] += max(0, actual) * damage / total


class Contributions:
    def __init__(self, expected, sides):
        self.expected = expected
        self.hp = [q["stats"]["hp"] for q in expected]
        self.seats = [
            dict(seat=i, team=i//5, side=sides[i//5], slot=i%5, hull=q["hull"], price=q["price"],
                 max_hp=self.hp[i], surface_damage=0.0, aa_damage=0.0, point_share=0.0)
            for i, q in enumerate(expected)
        ]
        self.finished = False

    def __call__(self, game):
        if game.tick == 1:
            for ship, q in zip(game.ships, self.expected):
                equipment = game.arsenal.mounts(ship.seat, game.tick)
                mounts = [{k:v for k,v in m.items() if k != "remaining"} for m in equipment]
                roles = [g.kind for g in game.aviation.groups[ship.seat]]
                if (vars(ship.hull) != q["stats"] or mounts != q["mounts"]
                        or roles != q["hangar_roles"] or self.hp[ship.seat] != ship.max_hp):
                    raise RuntimeError(f"Actual equipment differs from quote for seat {ship.seat}")

        ship_hits, air_hits, air_loss = defaultdict(Counter), defaultdict(Counter), {}
        for e in game.events:
            if e["type"] == "hit":
                ship_hits[e["target"]][e["owner"]] += e["damage"]
            elif e["type"] in ("aa_tracer", "aa_flak"):
                air_hits[e["target"], e["target_group"]][e["owner"]] += e["damage"]
            elif e["type"] == "aa":
                air_loss[e["owner"], e["id"]] = e["damage"]
            elif e["type"] == "score":
                point = game.points[e["point"]]
                inside = [s.seat for s in game.ships if s.hp > 0 and game.teams[s.seat] == e["team"]
                          and (s.x-point["x"])**2 + (s.y-point["y"])**2 <= point["radius"]**2]
                if not inside or point["owner"] != e["team"] or point["contested"]:
                    raise RuntimeError("Scoring event without exclusive live occupants")
                for i in inside:
                    self.seats[i]["point_share"] += e["points"]/len(inside)
        for target, contributions in ship_hits.items():
            distribute(contributions, self.hp[target]-game.ships[target].hp, self.seats, "surface_damage")
        if air_loss.keys() != air_hits.keys():
            raise RuntimeError("Missing source or target for AA damage event")
        for target, loss in air_loss.items():
            distribute(air_hits[target], loss, self.seats, "aa_damage")
        self.hp = [s.hp for s in game.ships]
        if game.result is None:
            return

        for i, row in enumerate(self.seats):
            row.update(hp=self.hp[i], alive=self.hp[i] > 0, death_tick=game.died_at[i], kills=game.kills[i],
                       survival_ticks=game.tick if game.died_at[i] is None else game.died_at[i])
        for team in (0, 1):
            allies = [r for r in self.seats if r["team"] == team]
            opponents = [r for r in self.seats if r["team"] != team]
            score = sum(r["point_share"] for r in allies)
            inflicted = sum(r["surface_damage"] for r in allies)
            lost = sum(r["max_hp"]-r["hp"] for r in opponents)
            if not math.isclose(score, game.team_scores[team], abs_tol=1e-6):
                raise RuntimeError("Attributed capture total differs from scoreboard")
            if not math.isclose(inflicted, lost, abs_tol=1e-5):
                raise RuntimeError("Attributed ship damage differs from enemy HP lost")
        for row in self.seats:
            for field in ("surface_damage", "aa_damage", "point_share"):
                row[field] = round(row[field], 6)
        self.finished = True


def run_case(task):
    fixture, chart, seed, mirror, exe = task
    sides = ["right", "left"] if mirror else ["left", "right"]
    blueprints = fixture[sides[0]] + fixture[sides[1]]
    price = fixture["price"]
    with price_table(3455):
        reference = [design.quote(raw, 6).to_dict() for raw in blueprints]
    with price_table(price):
        expected, spend = verify_quotes(blueprints, reference, price)
        record = Contributions(expected, sides)
        packets = {}
        encode = match.fleet_intro

        def checked_intro(meta, seat, hulls):
            wire = encode(meta, seat, hulls)
            suffix = sdk_economy(expected, spend, meta["hit_scale"])
            if not wire.startswith(f"WARSHIP/6 {seat} team ".encode()) or not wire.endswith(suffix):
                raise RuntimeError(f"Incorrect public design or expenditure on SDK wire for seat {seat}")
            packets[seat] = hashlib.sha256(wire).hexdigest()
            return wire

        with patch.object(match, "fleet_intro", checked_intro):
            header, result = match.fleet_match("team", [exe]*10, [b["hull"] for b in blueprints], chart,
                                                rules_version=6, seed=seed, step_ms=STEP_MS, budget=BUDGET,
                                                designs=blueprints, on_tick=record)
        if result.get("faults") or not record.finished or len(packets) != 10:
            raise RuntimeError(f'Incomplete fixture {fixture["id"]}, {chart}, {seed}, mirror={mirror}: {result}')
        if header["designs"] != expected or header["budget"] != BUDGET or header["spend"] != spend:
            raise RuntimeError("Admitted roster or actual spend differs from the quotes")
        if header["teams"] != [0]*5+[1]*5 or len(header["players"]) != 10:
            raise RuntimeError("Expected ten separate strong controller seats")
    slot = fixture["focus"]
    focus = {side: 5*sides.index(side)+slot for side in sides}
    return dict(suite=fixture["suite"], fixture=fixture["id"], cl_price=price, map=chart, seed=seed,
                mirror=mirror, sides=sides, teams=header["teams"], kinds=header["kinds"], budget=BUDGET,
                spend=spend, designs=expected, sdk_intro_sha256=[packets[i] for i in range(10)],
                focus=focus, seats=record.seats, winner_side=sides[result["winner"]] if result["winner"]>=0 else "draw",
                **result)


def fixtures(suites, only):
    selected = []
    seen = set()
    for suite in suites:
        name = f"team_v6_{suite}"
        mod = import_module("."+name, __package__) if __package__ else import_module(name)
        for fixture in mod.fixtures():
            identifier = fixture["id"]
            if only and identifier not in only:
                continue
            key = (suite, identifier, fixture["price"])
            if (not isinstance(identifier, str) or not identifier.isascii() or not identifier
                    or key in seen or fixture["price"] not in FRAME_PRICES):
                raise ValueError(f"Invalid fixture identifier or CL price: {key}")
            if type(fixture["focus"]) is not int or not 0 <= fixture["focus"] < 5:
                raise ValueError(f"Invalid focus slot: {key}")
            if any(len(fixture[side]) != 5 or not all(isinstance(x,dict) for x in fixture[side])
                   for side in ("left", "right")):
                raise ValueError(f"Expected five blueprints per side: {key}")
            ordered = fixture["left"] + fixture["right"]
            with price_table(fixture["price"]):
                for start in (0,5):
                    if sum(design.quote(raw,6).price for raw in ordered[start:start+5]) > BUDGET:
                        raise ValueError(f"Over-budget fixture: {key}, side {start//5}")
            selected.append(dict(fixture, suite=suite))
            seen.add(key)
    missing = set(only or ()) - {f["id"] for f in selected}
    if missing or not selected:
        raise ValueError(f"No matching fixtures for {sorted(missing) or suites}")
    return selected


def summarize(games):
    groups = defaultdict(list)
    for row in games:
        groups[row["suite"],row["fixture"],row["cl_price"]].append(row)
    summary = []
    for (suite, name, price), rows in groups.items():
        wins = Counter(row["winner_side"] for row in rows)
        focus = {}
        for side in ("left","right"):
            sample = [r["seats"][r["focus"][side]] for r in rows]
            fields = ("surface_damage","aa_damage","point_share","kills","hp","alive","survival_ticks")
            focus[side] = {k:round(sum(r[k] for r in sample)/len(rows),6) for k in fields}
        summary.append(dict(suite=suite, fixture=name, cl_price=price, games=len(rows),
                            left_wins=wins["left"], right_wins=wins["right"], draws=wins["draw"],
                            mean_focus=focus))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", nargs="+", choices=SUITES, default=list(SUITES))
    parser.add_argument("--only", nargs="+", help="select fixture identifiers within the chosen suite(s)")
    parser.add_argument("--maps", nargs="+", choices=MAPS, default=list(MAPS))
    parser.add_argument("--seeds", nargs="+", type=int, default=[7,31])
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--output", type=Path, default=HERE/"results/v6/team-pricing.json")
    args = parser.parse_args()
    if args.workers < 1 or any(len(x) != len(set(x)) for x in (args.suite,args.maps,args.seeds)):
        parser.error("Use positive workers and distinct suites, maps and seeds")
    try:
        choices = fixtures(args.suite, args.only)
    except (ValueError, ImportError) as exc:
        parser.error(str(exc))
    _, exe = match.resolve_player("strong")
    tasks = [(f, chart, seed, mirror, exe) for f in choices for chart in args.maps
             for seed in args.seeds for mirror in (False,True)]
    source_names = [*SOURCES, *(f"team_v6_{s}.py" for s in args.suite)]
    hashes = {n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in source_names}
    games = []
    with ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn")) as workers:
        for i,row in enumerate(workers.map(run_case,tasks),1):
            games.append(row)
            print(f'{i}/{len(tasks)} {row["fixture"]} CL={row["cl_price"]} {row["map"]} '
                  f'{row["seed"]} mirror={row["mirror"]} {row["winner_side"]} {row["scores"]}', flush=True)
    meta = dict(rules_version=6, mode="team", budget=BUDGET, controller="strong", step_ms=STEP_MS,
                suite=args.suite, maps=args.maps, seeds=args.seeds, workers=args.workers,
                cl_frame_price_by_preset_price=FRAME_PRICES, source_sha256=hashes,
                executable_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                damage="Surface HP loss and capped AA pulses divided proportionally by source in the same tick.",
                point_share="Each award divided equally among living allied ship centres in its circle.")
    save(dict(meta=meta, fixtures=choices, summary=summarize(games), games=games),args.output)
    print(f"Wrote {len(games)} games to {args.output.resolve()}", flush=True)


if __name__ == "__main__":
    main()
