"""Mirrored V6 five-ship team trials with ten independent strong C++ controllers."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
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
FRAME_PRICES = {"cl": {3455: 475, 3800: 820}, "cve": {4800: 600, 4600: 400}}
REFERENCE_PRICES = {"cl": 3455, "cve": 4800}
SUITE_HULLS = {"light": "cl", "heavy": "cl", "cve": "cve", "solo": "cve"}
SOLO_PRICE = 4600
STEP_MS = 2000
DEFAULT_SUITES = ("light", "heavy")
SOURCES = ("team_v6_benchmark.py", "design_benchmark.py", "design.py", "fleet.py", "aviation.py",
           "simulation.py", "weapons.py", "match.py", "protocol.py", "build.py", "warship.hpp",
           "baseline.cpp", "strong.cpp")


def price_table(hull, price):
    """Local to this worker and reverted after each case, including failed matches."""
    frames = {hull: replace(design.FRAMES_V6[hull], price=FRAME_PRICES[hull][price])}
    if hull == "cl":
        # The earlier CL and heavy-ship experiments bought their CVEs for 4,800.
        frames["cve"] = replace(design.FRAMES_V6["cve"], price=FRAME_PRICES["cve"][4800])
    return patch.dict(design.FRAMES_V6, frames)


def suite_prices(suite, price=None):
    hull = SUITE_HULLS[suite]
    if suite == "solo":
        official = design.quote(design.preset_design(hull, 6), 6).price
        if official != SOLO_PRICE or price not in (None, SOLO_PRICE):
            raise ValueError(f"Solo requires the official V6 CVE price of {SOLO_PRICE}, catalog={official}, fixture={price}")
        return nullcontext()
    return price_table(hull, REFERENCE_PRICES[hull] if price is None else price)


def verify_quotes(blueprints, reference, hull, price, reference_price):
    expected = [design.quote(raw, 6).to_dict() for raw in blueprints]
    for original, actual in zip(reference, expected):
        extra = price - reference_price if original["hull"] == hull else 0
        adjusted = dict(original, price=original["price"]+extra,
                        prices=dict(original["prices"], frame=original["prices"]["frame"]+extra))
        if actual != adjusted:
            raise RuntimeError(f"{hull.upper()} price changed a combat parameter or an unrelated purchase")
    spend = [sum(q["price"] for q in expected[i:i+5]) for i in (0, 5)]
    if spend != [BUDGET, BUDGET] or design.quote(design.preset_design(hull, 6), 6).price != price:
        raise ValueError(f"Illegal fixture: {hull.upper()} {price}, team costs {spend}, required {BUDGET}")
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


def damage_shares(potential, actual):
    """Yield each source's share of the HP actually removed from one target."""
    total = sum(potential.values())
    if actual < -1e-6 or actual > total + 2e-5:
        raise RuntimeError(f"Inconsistent damage events: {actual} vs {total}")
    if total > 0:
        for source, damage in potential.items():
            yield source, max(0, actual) * damage / total


class Contributions:
    def __init__(self, expected, sides):
        self.expected = expected
        self.hp = [q["stats"]["hp"] for q in expected]
        self.capture_work = defaultdict(Counter)
        self.point_holders = {}
        self.seats = [
            dict(seat=i, team=i//5, side=sides[i//5], slot=i%5, hull=q["hull"], price=q["price"],
                 max_hp=self.hp[i], surface_damage=0.0, enemy_collision_damage=0.0,
                 friendly_collision_damage=0.0, aa_damage=0.0, point_share=0.0)
            for i, q in enumerate(expected)
        ]
        self.finished = False

    def track_capture_work(self, game):
        captured = {e["point"]: e["team"] for e in game.events if e["type"] == "capture"}
        for point in game.points:
            key = point["id"]
            work = self.capture_work[key]
            team = captured.get(key, point["capturing_team"])
            if team < 0:
                work.clear()
                continue
            if point["contested"]:
                continue
            if point["capture_ticks"] == 1:
                work.clear()
            inside = [s.seat for s in game.ships if s.hp > 0 and game.teams[s.seat] == team
                      and (s.x-point["x"])**2 + (s.y-point["y"])**2 <= point["radius"]**2]
            if not inside:
                raise RuntimeError("Capture advanced without an occupying ship")
            for seat in inside:
                work[seat] += 1 / len(inside)
            if key in captured:
                if not math.isclose(sum(work.values()), point["capture_required"]):
                    raise RuntimeError("Personal capture contributions differ from the point timer")
                self.point_holders[key] = work.copy()
                work.clear()

    def __call__(self, game):
        if game.tick == 1:
            for ship, q in zip(game.ships, self.expected):
                equipment = game.arsenal.mounts(ship.seat, game.tick)
                mounts = [{k:v for k,v in m.items() if k != "remaining"} for m in equipment]
                roles = [g.kind for g in game.aviation.groups[ship.seat]]
                if (vars(ship.hull) != q["stats"] or mounts != q["mounts"]
                        or roles != q["hangar_roles"] or self.hp[ship.seat] != ship.max_hp):
                    raise RuntimeError(f"Actual equipment differs from quote for seat {ship.seat}")

        self.track_capture_work(game)
        ship_hits, air_hits, air_loss = defaultdict(Counter), defaultdict(Counter), {}
        for e in game.events:
            if e["type"] == "hit":
                ship_hits[e["target"]][e["owner"], "surface_damage"] += e["damage"]
            elif e["type"] == "collision":
                owner, target = e["owner"], e["target"]
                friendly = game.teams[owner] == game.teams[target]
                field = "friendly_collision_damage" if friendly else "enemy_collision_damage"
                ship_hits[target][owner, field] += e["damage"]
            elif e["type"] in ("aa_tracer", "aa_flak"):
                air_hits[e["target"], e["target_group"]][e["owner"]] += e["damage"]
            elif e["type"] == "aa":
                air_loss[e["owner"], e["id"]] = e["damage"]
            elif e["type"] == "score":
                point = game.points[e["point"]]
                if point["owner"] != e["team"] or point["score_blocked"]:
                    raise RuntimeError("Scoring event on a blocked or unowned point")
                for seat, ticks in self.point_holders[e["point"]].items():
                    self.seats[seat]["point_share"] += e["points"] * ticks / point["capture_required"]
        for target, contributions in ship_hits.items():
            for (owner, field), amount in damage_shares(contributions, self.hp[target]-game.ships[target].hp):
                self.seats[owner][field] += amount
        if air_loss.keys() != air_hits.keys():
            raise RuntimeError("Missing source or target for AA damage event")
        for target, loss in air_loss.items():
            for owner, amount in damage_shares(air_hits[target], loss):
                self.seats[owner]["aa_damage"] += amount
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
            inflicted = sum(r["surface_damage"] + r["enemy_collision_damage"] for r in allies)
            friendly_loss = sum(r["friendly_collision_damage"] for r in opponents)
            lost = sum(r["max_hp"]-r["hp"] for r in opponents)
            if not math.isclose(score, game.team_scores[team], abs_tol=1e-6):
                raise RuntimeError("Attributed capture total differs from scoreboard")
            if not math.isclose(inflicted + friendly_loss, lost, abs_tol=1e-5):
                raise RuntimeError("Attributed ship damage differs from enemy HP lost")
        for row in self.seats:
            for field in ("surface_damage", "enemy_collision_damage", "friendly_collision_damage",
                          "aa_damage", "point_share"):
                row[field] = round(row[field], 6)
        self.finished = True


def run_case(task):
    fixture, chart, seed, mirror, exe = task
    sides = ["right", "left"] if mirror else ["left", "right"]
    blueprints = fixture[sides[0]] + fixture[sides[1]]
    price = fixture["price"]
    suite = fixture["suite"]
    hull = SUITE_HULLS[suite]
    with suite_prices(suite):
        reference_price = design.quote(design.preset_design(hull, 6), 6).price
        reference = [design.quote(raw, 6).to_dict() for raw in blueprints]
    with suite_prices(suite, price):
        expected, spend = verify_quotes(blueprints, reference, hull, price, reference_price)
        record = Contributions(expected, sides)
        observe = record
        if suite == "solo":
            module = import_module(".team_v6_air", __package__) if __package__ else import_module("team_v6_air")
            air = module.AirContributions(expected)

            def observe(game):
                record(game)
                air.observe(game)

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
                                                designs=blueprints, on_tick=observe)
        if result.get("faults") or not record.finished or len(packets) != 10:
            raise RuntimeError(f'Incomplete fixture {fixture["id"]}, {chart}, {seed}, mirror={mirror}: {result}')
        if header["designs"] != expected or header["budget"] != BUDGET or header["spend"] != spend:
            raise RuntimeError("Admitted roster or actual spend differs from the quotes")
        if header["teams"] != [0]*5+[1]*5 or len(header["players"]) != 10:
            raise RuntimeError("Expected ten separate strong controller seats")
        if suite == "solo":
            air.finish(record.seats)
            if not all(isinstance(row.get("aviation"), dict) for row in record.seats):
                raise RuntimeError("Missing aviation diagnostics for a solo fixture seat")
    slot = fixture["focus"]
    focus = {side: 5*sides.index(side)+slot for side in sides}
    return dict(suite=fixture["suite"], fixture=fixture["id"], **{f"{hull}_price": price}, map=chart, seed=seed,
                mirror=mirror, sides=sides, teams=header["teams"], kinds=header["kinds"], budget=BUDGET,
                spend=spend, designs=expected, sdk_intro_sha256=[packets[i] for i in range(10)],
                focus=focus, seats=record.seats, winner_side=sides[result["winner"]] if result["winner"]>=0 else "draw",
                **result)


def fixtures(suites, only):
    selected = []
    seen = set()
    for suite in suites:
        name = f"team_v6_{suite}"
        hull = SUITE_HULLS[suite]
        mod = import_module("."+name, __package__) if __package__ else import_module(name)
        with suite_prices(suite):
            candidates = mod.fixtures()
        for fixture in candidates:
            identifier = fixture["id"]
            if only and identifier not in only:
                continue
            key = (suite, identifier, fixture["price"])
            if (not isinstance(identifier, str) or not identifier.isascii() or not identifier
                    or key in seen or fixture["price"] not in FRAME_PRICES[hull]):
                raise ValueError(f"Invalid fixture identifier or {hull.upper()} price: {key}")
            if type(fixture["focus"]) is not int or not 0 <= fixture["focus"] < 5:
                raise ValueError(f"Invalid focus slot: {key}")
            if any(len(fixture[side]) != 5 or not all(isinstance(x,dict) for x in fixture[side])
                   for side in ("left", "right")):
                raise ValueError(f"Expected five blueprints per side: {key}")
            ordered = fixture["left"] + fixture["right"]
            with suite_prices(suite, fixture["price"]):
                for start in (0,5):
                    spend = sum(design.quote(raw,6).price for raw in ordered[start:start+5])
                    if spend != BUDGET:
                        raise ValueError(f"Fixture {key}, side {start//5} spends {spend}, expected {BUDGET}")
            selected.append(dict(fixture, suite=suite))
            seen.add(key)
    missing = set(only or ()) - {f["id"] for f in selected}
    if missing or not selected:
        raise ValueError(f"No matching fixtures for {sorted(missing) or suites}")
    return selected


def summarize(games):
    groups = defaultdict(list)
    for row in games:
        hull = SUITE_HULLS[row["suite"]]
        groups[row["suite"],row["fixture"],row[f"{hull}_price"]].append(row)
    summary = []
    for (suite, name, price), rows in groups.items():
        wins = Counter(row["winner_side"] for row in rows)
        focus = {}
        for side in ("left","right"):
            sample = [r["seats"][r["focus"][side]] for r in rows]
            fields = ("surface_damage","aa_damage","point_share","kills","hp","alive","survival_ticks")
            focus[side] = {k:round(sum(r[k] for r in sample)/len(rows),6) for k in fields}
            for k in ("enemy_collision_damage", "friendly_collision_damage"):
                focus[side][k] = round(sum(r.get(k, 0.0) for r in sample) / len(rows), 6)
        summary.append(dict(suite=suite, fixture=name, **{f"{SUITE_HULLS[suite]}_price": price}, games=len(rows),
                            left_wins=wins["left"], right_wins=wins["right"], draws=wins["draw"],
                            mean_focus=focus))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", nargs="+", choices=SUITE_HULLS, default=list(DEFAULT_SUITES))
    parser.add_argument("--only", nargs="+", help="select fixture identifiers within the chosen suite(s)")
    parser.add_argument("--maps", nargs="+", choices=MAPS, default=list(MAPS))
    parser.add_argument("--seeds", nargs="+", type=int, default=[7,31])
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output is None:
        filename = "team-pricing.json"
        if args.suite == ["cve"]:
            filename = "cve-team-pricing.json"
        elif args.suite == ["solo"]:
            filename = "solo-cve-team.json"
        elif "cve" in args.suite or "solo" in args.suite:
            filename = "team-" + "-".join(args.suite) + ".json"
        args.output = HERE/"results/v6"/filename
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
    if "solo" in args.suite:
        source_names.append("team_v6_air.py")
    hashes = {n:hashlib.sha256((HERE/n).read_bytes()).hexdigest() for n in source_names}
    games = []
    with ProcessPoolExecutor(args.workers, mp_context=multiprocessing.get_context("spawn")) as workers:
        for i,row in enumerate(workers.map(run_case,tasks),1):
            games.append(row)
            hull = SUITE_HULLS[row["suite"]]
            print(f'{i}/{len(tasks)} {row["fixture"]} {hull.upper()}={row[hull+"_price"]} {row["map"]} '
                  f'{row["seed"]} mirror={row["mirror"]} {row["winner_side"]} {row["scores"]}', flush=True)
    meta = dict(rules_version=6, mode="team", budget=BUDGET, controller="strong", step_ms=STEP_MS,
                suite=args.suite, maps=args.maps, seeds=args.seeds, workers=args.workers,
                source_sha256=hashes,
                executable_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                damage="Effective HP loss is divided proportionally across simultaneous sources. "
                       "surface_damage is weapon damage to ships. enemy_collision_damage and "
                       "friendly_collision_damage measure HP removed from opponents and allies, respectively. "
                       "aa_damage counts capped AA pulses.",
                point_share="Holding points go to the ships that captured the point. Each active capture tick "
                            "is shared equally among its occupying ships, including the final tick.")
    if "solo" in args.suite:
        meta["solo_cve_price_source"] = "Official V6 preset catalog"
    for hull in dict.fromkeys(SUITE_HULLS[suite] for suite in args.suite if suite != "solo"):
        meta[f"{hull}_frame_price_by_preset_price"] = FRAME_PRICES[hull]
    save(dict(meta=meta, fixtures=choices, summary=summarize(games), games=games),args.output)
    print(f"Wrote {len(games)} games to {args.output.resolve()}", flush=True)


if __name__ == "__main__":
    main()
