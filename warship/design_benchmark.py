"""Measure fifth-edition loadouts with paired, independently controlled C++ ships."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from . import design, weapons
    from .match import fleet_match, resolve_player
    from .simulation import HULLS, HZ, MAPS
else:
    import design
    import weapons
    from match import fleet_match, resolve_player
    from simulation import HULLS, HZ, MAPS


HERE = Path(__file__).resolve().parent
ROLES = ("fighter", "bomber", "torpedo")
INITIAL = {"torpedo5":(14,260), "hangar_fighter":(18,430),
           "hangar_bomber":(24,460), "hangar_torpedo":(22,480)}
PROFILES = {
    "ca_guns": ("ca", ["medium2"]*3),
    "ca_torpedoes": ("ca", ["torpedo5"]*3),
    "ca_four_torpedoes": ("ca", ["torpedo5"]*4),
    "ca_light_heavy": ("ca", ["light1"]*5+["heavy2"]*2),
    "ca_medium_torpedoes": ("ca", ["medium3"]*2+["torpedo3"]*3),
    "cve_guns": ("cve", ["heavy3","heavy3","light2"]),
    "cve_air3": ("cve", ["hangar_fighter","hangar_bomber","hangar_torpedo"]),
    "cve_air4": ("cve", ["hangar_fighter","hangar_bomber","hangar_torpedo","hangar_bomber"]),
    "cve_air2": ("cve", ["hangar_bomber","hangar_torpedo"]),
    "cve_support": ("cve", ["hangar_fighter","hangar_bomber"]),
    "cv_escort": ("cv", ["hangar_bomber"]),
}
ESCORTS = ["preset_dd","preset_ca","preset_bb","cv_escort"]
TORPEDO_ESCORTS = ["preset_bb","preset_cve","ca_light_heavy","ca_guns"]
SCENARIOS = {
    "guns_torpedoes": ("ca_guns","ca_torpedoes"),
    "heavy_tubes": ("ca_guns","ca_torpedoes"),
    "cheap_tubes": ("ca_guns","ca_four_torpedoes"),
    "mixed_racks": ("ca_light_heavy","ca_medium_torpedoes"),
    "guns_air": ("cve_guns","cve_air3"),
    "discount_air": ("cve_guns","cve_air4"),
    "premium_air": ("cve_guns","cve_air2"),
}
PRICE_SETS = {"cheap_tubes","heavy_tubes","discount_air","premium_air","official"}


def price_set(scenario):
    if scenario.startswith("team_final_"):
        return "official"
    name = scenario.removeprefix("team_")
    return name if name in PRICE_SETS else "initial"


def variant(scenario):
    # Patch the same catalog that the match's referee will use. The context
    # restores the defaults when a worker moves on to the next match.
    scenario = price_set(scenario)
    if scenario=="official":
        return nullcontext()
    parts = {k:replace(design.MODULES[k], mass=m, price=p) for k,(m,p) in INITIAL.items()}
    if scenario=="discount_air":
        for role in ROLES:
            key = "hangar_"+role
            item = parts[key]
            parts[key] = replace(item, price=(3*item.price+2)//4)
    elif scenario=="heavy_tubes":
        parts["torpedo5"] = replace(parts["torpedo5"],mass=21)
    elif scenario=="cheap_tubes":
        parts["torpedo5"] = replace(parts["torpedo5"],price=195)
    elif scenario=="premium_air":
        for role in ROLES:
            key = "hangar_"+role
            parts[key] = replace(parts[key],price=3*parts[key].price//2)
    return patch.dict(design.MODULES,parts)


def blueprint(label):
    if label.startswith("preset_"):
        return design.preset_design(label.removeprefix("preset_"))
    kind, modules = PROFILES[label]
    raw = dict(design.preset_design(kind), modules=list(modules))
    if label=="cve_support":
        raw["compartments"] = 44.9
    return raw


def pricing():
    names = list(dict.fromkeys([*PROFILES,*ESCORTS,*TORPEDO_ESCORTS]))
    fits = {k:dict(blueprint=blueprint(k),quotes={}) for k in names}
    for price_set in ("official","initial","cheap_tubes","heavy_tubes","discount_air","premium_air"):
        with variant(price_set):
            for fit in fits.values():
                try:
                    q = design.quote(fit["blueprint"])
                except ValueError as err:
                    # Some stock escorts exceed the mass cap under the raised
                    # torpedo weight. They are not fielded in that experiment.
                    fit["quotes"][price_set] = dict(error=str(err))
                    continue
                fit["quotes"][price_set] = dict(price=q.price, mass=q.mass, weapon_mass=q.weapon_mass,
                                               hp=q.hull.hp, cruise=q.hull.cruise, delay=q.hull.delay)
    def price(key, which="initial"):
        return fits[key]["quotes"][which]["price"]
    # Pin all arms of each experiment to the same cap, including the expensive
    # alternatives just below it. The store must reject the next larger fit.
    tubes = max(price("ca_guns"),price("ca_torpedoes","heavy_tubes"),price("ca_four_torpedoes","cheap_tubes"))
    mixed = max(price(k) for k in ("ca_light_heavy","ca_medium_torpedoes"))
    deck = max(price("cve_guns"),price("cve_air3"),price("cve_air4","discount_air"),price("cve_air2","premium_air"))
    if price("cve_air4")<=deck or price("cve_air3","premium_air")<=deck or price("ca_four_torpedoes")<=tubes:
        raise RuntimeError("The price change no longer forces the tested loadout change.")
    team = deck + sum(price(k,"premium_air") for k in ESCORTS)
    team_final = deck + sum(price(k,"official") for k in ESCORTS)
    tube_team = tubes + sum(price(k) for k in TORPEDO_ESCORTS)
    return fits, dict(guns_torpedoes=tubes,heavy_tubes=tubes,cheap_tubes=tubes,mixed_racks=mixed,
                      guns_air=deck,discount_air=deck,premium_air=deck,team_air=team,team_premium_air=team,
                      team_tubes=tube_team,team_cheap_tubes=tube_team,
                      team_final_air=team_final,team_final_support=team_final)


def arsenal_counts(mounts):
    counts = Counter()
    for weapon, barrels in mounts:
        counts[weapon.kind] += barrels
    return dict(counts)


def reference():
    rows = {}
    for kind, legacy in HULLS.items():
        q = design.quote(design.preset_design(kind))
        legacy_groups = (("fighter", "bomber", "torpedo") *
                         {"cve": 1, "cv": 2}.get(kind, 0))
        rows[kind] = dict(
            legacy_hull=asdict(legacy), design_hull=asdict(q.hull),
            legacy_barrels=arsenal_counts(weapons.LOADOUTS[kind]),
            design_barrels=arsenal_counts(q.mounts),
            legacy_racks=len(weapons.LOADOUTS[kind]), design_racks=len(q.mounts),
            legacy_hangars=dict(Counter(legacy_groups)), design_hangars=dict(Counter(q.hangar_roles)),
            price=q.price, mass=float(q.mass), weapon_mass=float(q.weapon_mass))
    return rows


def catalog():
    rows = {}
    light = design.MODULES["light1"]
    target = SimpleNamespace(armor=2, max_hp=100)
    for name,item in design.MODULES.items():
        units = item.barrels if item.weapon else 1
        row = dict(price=item.price, mass=float(item.mass),
                   price_per_unit=round(item.price/units,3), mass_per_unit=round(float(item.mass)/units,3),
                   price_index=round(item.price/light.price,3), mass_index=round(float(item.mass/light.mass),3))
        if item.weapon:
            spec = item.weapon
            ammo = ["TORP"] if spec==weapons.TORPEDO else ["HE","AP"]
            damage = max(weapons._damage(spec,a,7500,target) for a in ammo)
            per_minute = damage*units*60*HZ/spec.reload
            row.update(barrels=units, range=spec.range, reload_seconds=spec.reload/HZ,
                       perfect_damage_per_minute=round(per_minute,3),
                       perfect_dpm_per_100_coins=round(per_minute*100/item.price,3),
                       perfect_dpm_per_10_mass=round(per_minute*10/float(item.mass),3))
        else:
            row["airframes"] = 6
        rows[name] = row
    return rows


def run_case(case, placements=None, replay=None):
    scenario, chart, seed, mirror, bot, labels, blueprints, budget = case
    metrics = [Counter() for _ in blueprints]
    final_hp = []
    end_points = []
    def record(game):
        for e in game.events:
            event = e["type"]
            if event in ("fire", "hit"):
                category = "air" if "group" in e else "torpedo" if e["ammo"] == "TORP" else "gun"
                m = metrics[e["owner"]]
                if event == "fire":
                    m[category+"_rounds"] += e["count"]
                    if category=="gun":
                        m[e["kind"]+"_rounds"] += e["count"]
                else:
                    m[category+"_hits"] += 1
                    m[category+"_damage"] += e["damage"]
                    if category=="gun":
                        m[e["kind"]+"_hits"] += 1
                        m[e["kind"]+"_damage"] += e["damage"]
            elif event == "launch":
                metrics[e["owner"]]["launches"] += 1
            elif event == "plane_down":
                metrics[e["owner"]]["lost_planes"] += e["count"]
            elif event in ("aa_tracer","aa_flak"):
                key="fighter_aa" if e["group"]>=0 else "ship_aa"
                metrics[e["owner"]][key] += e["damage"]
            elif event == "storm":
                metrics[e["target"]]["storm"] += e["damage"]
        if mode=="team":
            for i in (0,5):
                for target in game.ships:
                    if game.teams[target.seat]!=game.teams[i] and game.aviation.spots(i,target):
                        metrics[i]["air_spotted_enemy_ticks"] += 1
        if game.result is not None:
            final_hp.extend(round(s.hp, 3) for s in game.ships)
            if placements is not None:
                end_points.extend(dict(p) for p in game.points)

    mode = "ffa" if len(blueprints) == 2 else "team"
    with variant(scenario):
        quotes = [design.quote(b) for b in blueprints]
        _, result = fleet_match(mode, [bot]*len(quotes), [q.kind for q in quotes], chart,
                                designs=blueprints, budget=budget, seed=seed, placements=placements,
                                replay=replay, on_tick=record)
    if "faults" in result or len(final_hp) != len(blueprints):
        raise RuntimeError(f"Fixture failed for {scenario}, {chart}, {seed}, mirror={mirror}: {result}")
    row = dict(scenario=scenario, price_set=price_set(scenario), mode=mode, map=chart, seed=seed, mirror=mirror,
                budget=budget, labels=labels, spent=[q.price for q in quotes],
                metrics=[{k:round(v,3) for k,v in sorted(m.items())} for m in metrics],
                final_hp=final_hp, **{k:v for k,v in result.items() if k!="mode"})
    if placements is not None:
        row.update(placements=placements, terminal_points=end_points)
    return row


def domination_witness(exe, chart, seed, replay):
    fast=dict(design.preset_design("dd"),modules=[])
    slow=dict(design.preset_design("bb"),modules=[],power=1,integration=0,control=0,compartments=140,armor=8)
    budget=5*max(design.quote(fast).price,design.quote(slow).price)
    fast_spawns = [(3000,13000,65),(8000,8500,45),(13000,3000,20),(4500,10000,70),(10500,6000,45)]
    rows=[]
    for mirror in (False,True):
        blueprints=[slow]*5+[fast]*5 if mirror else [fast]*5+[slow]*5
        labels=["fast_dd" if b is fast else "slow_bb" for b in blueprints]
        spawns=[dict(x=x,y=y,heading=h) for x,y,h in fast_spawns]
        if mirror:
            spawns=[None]*5+[dict(x=60000-p["x"],y=60000-p["y"],heading=(p["heading"]+180)%360) for p in spawns]
        else:
            spawns += [None]*5
        case=("team_final_domination",chart,seed,mirror,exe,labels,blueprints,budget)
        row=run_case(case,spawns,None if mirror else replay)
        if row["reason"]!="domination" or not all(p["owner"]==int(mirror) and not p["contested"] for p in row["terminal_points"]):
            raise RuntimeError(f"Expected three simultaneous uncontested points, got {row['reason']}.")
        rows.append(row)
    return dict(fits=dict(fast_dd=fast,slow_bb=slow),games=rows)


def save(report, path):
    """Keep one row per match and replace the old report only after success."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", encoding="utf-8", newline="\n", delete=False, dir=path.parent) as stream:
        tmp = Path(stream.name)
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as stream:
            meta=json.dumps({k:v for k,v in report.items() if k!="games"}, indent=2)
            stream.write(meta[:-2]+',\n  "games": [\n')
            stream.write(",\n".join("    "+json.dumps(row, separators=(",",":")) for row in report["games"]))
            stream.write("\n  ]\n}\n")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bot", default="baseline")
    parser.add_argument("--maps", nargs="+", choices=MAPS, default=["strait","atoll"])
    parser.add_argument("--seeds", nargs="+", type=int, default=[7,31])
    parser.add_argument("--workers", type=int, default=2)
    team_cases = (("team_air","cve_guns","cve_air3",ESCORTS),
                  ("team_premium_air","cve_guns","cve_air2",ESCORTS),
                  ("team_tubes","ca_guns","ca_torpedoes",TORPEDO_ESCORTS),
                  ("team_cheap_tubes","ca_guns","ca_four_torpedoes",TORPEDO_ESCORTS),
                  ("team_final_air","cve_guns","cve_air2",ESCORTS),
                  ("team_final_support","cve_air2","cve_support",ESCORTS))
    parser.add_argument("--scenarios", nargs="+", choices=[*SCENARIOS,*(row[0] for row in team_cases)],
                        help="optional subset of the scheduled comparisons")
    parser.add_argument("--witness", action="store_true", help="two unarmed games that win by simultaneous occupation")
    parser.add_argument("--witness-replay", type=Path, default=HERE/"replays/domination-v5.json")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.workers < 1 or len(args.maps)!=len(set(args.maps)) or len(args.seeds)!=len(set(args.seeds)):
        parser.error("Use positive workers, distinct maps and distinct seeds.")
    bot_name, exe = resolve_player(args.bot)
    sources = ("design.py","fleet.py","aviation.py","simulation.py","weapons.py",
               "match.py","protocol.py","warship.hpp","baseline.cpp")
    hashes = {p:hashlib.sha256((HERE/p).read_bytes()).hexdigest() for p in sources}
    provenance=dict(rules_version=5,bot=bot_name,binary_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                    source_sha256=hashes)
    output=args.output or HERE/"results"/"v5"/("domination.json" if args.witness else "design-benchmark.json")
    if args.witness:
        demo=domination_witness(exe,args.maps[0],args.seeds[0],args.witness_replay)
        save(dict(provenance,**demo),output)
        print(output.resolve())
        return
    fits,budgets = pricing()
    cases = []
    for scenario,(left,right) in SCENARIOS.items():
        for chart in args.maps:
            for seed in args.seeds:
                for mirror in (False,True):
                    labels = [right,left] if mirror else [left,right]
                    cases.append((scenario,chart,seed,mirror,exe,labels,[blueprint(k) for k in labels],budgets[scenario]))
    for scenario,left,right,escorts in team_cases:
        for seed in args.seeds:
            for mirror in (False, True):
                slots = [right,left] if mirror else [left,right]
                labels = [label for slot in slots for label in [slot,*escorts]]
                cases.append((scenario,args.maps[0],seed,mirror,exe,labels,
                              [blueprint(k) for k in labels],budgets[scenario]))
    rows = []
    if args.scenarios:
        cases=[case for case in cases if case[0] in args.scenarios]
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        for row in pool.map(run_case,cases):
            rows.append(row)
            print(f"{len(rows)}/{len(cases)} {row['scenario']} {row['map']} {row['seed']} "
                  f"{row['labels']} => {row['winner']}", flush=True)
    report = dict(provenance, maps=args.maps,seeds=args.seeds,reference=reference(),modules=catalog(),fits=fits,
                  budgets=budgets, initial_tested_modules={k:dict(mass=m,price=p) for k,(m,p) in INITIAL.items()},
                  variants=dict(heavy_tubes={"torpedo5_mass":21},cheap_tubes={"torpedo5_price":195},
                                discount_air={"hangar_prices":[323,345,360]},premium_air={"hangar_prices":[645,690,720]}),
                  games=rows)
    save(report,output)
    print(output.resolve())


if __name__ == "__main__":
    main()
