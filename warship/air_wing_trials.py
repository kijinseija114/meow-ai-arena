"""Paired, known-contact aviation trials using the official V6 movement and damage step."""
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
from itertools import product
import math
from pathlib import Path
from statistics import mean

from .aviation import (AIR_SPEED, FIGHTER_AMMO, TORPEDO_APPROACH_RADIUS, TORPEDO_DIVE_TICKS,
                       V6_AIRCRAFT_SIGHT_MULTIPLIER, V6_VISION_DIVISOR, Aviation)
from .design import MODULES, preset_design, quote
from .design_benchmark import save
from .simulation import HZ, SIZE, Ship, Spawn
from .weapons import Arsenal, TORPEDO, V6_AIR_TORPEDO, V6_BOMB


HERE = Path(__file__).resolve().parent
TARGETS = ("dd", "cl", "ca", "bb")
SCREENS = ("alone", "cruiser", "fighter", "both")
COURSES = tuple(product((0, 60, 120, 180, 240, 300), (0, 45, -45)))


def order(plane, target, arming_distance, torpedo_approach):
    # Identical known-contact tracking for both attackers. Commit to a fixed
    # release tile at close range, then let the game's dive/drop run normally.
    distance = math.hypot(target.x-plane.x, target.y-plane.y)
    if plane.state == "attack" and distance < 2800:
        return {}
    speed = math.hypot(target.vx, target.vy)
    if plane.kind == "torpedo":
        drop = arming_distance + target.radius + 500 if arming_distance else round(min(1250, max(300, 1250-speed)))
        latency = drop / TORPEDO.torpedo_speed
    else:
        drop = round(min(1700, max(900, 1700-0.65*speed)))
        latency = 1.25  # one second committed dive and 0.25 seconds of bomb flight
    lead = max(0, min(7, (distance-drop)/AIR_SPEED[plane.kind]+latency))
    if plane.kind == "torpedo" and torpedo_approach:
        approach = max(0, distance-drop-TORPEDO_APPROACH_RADIUS)
        lead = min(12, TORPEDO_DIVE_TICKS/HZ + latency + approach/AIR_SPEED[plane.kind])
    x = max(0, min(SIZE, round(target.x+lead*target.vx)))
    y = max(0, min(SIZE, round(target.y+lead*target.vy)))
    return dict(group=0, air_order="ATTACK", air_x=x, air_y=y, drop_distance=drop,
                drop_heading=round(math.degrees(math.atan2(y-plane.y, x-plane.x))) % 360)


def trial(kind, hull, screen, initial_hp, course, arming_distance=V6_AIR_TORPEDO.arming_distance,
          torpedo_approach=True):
    heading, rudder = course
    kinds = ["cve", hull, "ca", "cve"]
    teams = [0, 1, 1, 1]
    poses = [(14_000,30_000,0), (30_000,30_000,heading),
             (30_000,32_500,heading), (55_000,55_000,225)]
    fits = [quote(preset_design(h,6),6) for h in kinds]
    ships = [Ship(i,h,Spawn(*p),f.hull) for i,(h,p,f) in enumerate(zip(kinds,poses,fits))]
    if screen not in ("cruiser", "both"):
        ships[2].hp = 0
    target = ships[1]
    for ship in ships[1:3]:
        ship.throttle = 100
        angle = math.radians(heading)
        ship.vx, ship.vy = (ship.hull.cruise * a for a in (math.cos(angle), math.sin(angle)))
    protected = screen in ("fighter", "both")
    hangars = [[kind], [], [], ["fighter"] if protected else []]
    air = Aviation(kinds, teams, hangars=hangars, vision_divisor=V6_VISION_DIVISOR,
                   torpedo_approach=torpedo_approach, aircraft_sight_multiplier=V6_AIRCRAFT_SIGHT_MULTIPLIER)
    air_torpedo = replace(V6_AIR_TORPEDO, arming_distance=arming_distance)
    arsenal = Arsenal(kinds, teams=teams, loadouts=[[] for _ in kinds], bomb=V6_BOMB, air_torpedo=air_torpedo)
    strike = air.groups[0][0]
    strike.hp = initial_hp
    guard = None
    if protected:
        guard = air.groups[3][0]
        # A patrol already assigned to cover the target before the known-contact
        # window opens. Its carrier is far outside AA range at initial contact.
        air._launch(guard, ships[3])
        guard.x, guard.y = target.x, target.y
    stats = Counter()
    released = False
    entered_dive = False
    for tick in range(150*HZ):
        actions = [{}, {}, {}, {}]
        actions[0] = order(strike, target, arming_distance, torpedo_approach)
        if guard is not None and guard.airborne:
            x,y = target.x,target.y
            # Hold station until the defending team can actually see the incoming aircraft.
            if strike in air.visible_groups(3, ships):
                x,y = strike.x,strike.y
            actions[3] = dict(group=0, air_order="MOVE", air_x=x, air_y=y)
        deck_events = air.begin_tick(tick, ships, [{"launch":0} if tick==0 else {}, {}, {}, {}], actions, arsenal)
        if any(e["type"] == "dive" and e["owner"] == 0 for e in deck_events):
            entered_dive = True
        in_dive = strike.state == "dive"
        outbound = strike.payload == 1
        target.move(100, rudder, ())
        if ships[2].hp > 0:
            ships[2].move(100, rudder, ())
        events = air.advance(tick+1, ships) + arsenal.advance(tick+1, ships, ())
        for e in events:
            if e["type"] == "fire":
                released = True
            elif e["type"] == "hit":
                stats["target_hits" if e["target"]==1 else "other_hits"] += 1
            elif e["type"] == "aa" and e["owner"] == 0:
                phase = "dive" if in_dive else "outbound" if outbound else "return"
                stats[phase+"_aa_hp"] += e["damage"]
            elif e["type"] == "aa_tracer" and e["group"] >= 0:
                # Only one fighter source. Clip its share of the combined AA
                # pulse to the actual HP removed, like the team event ledger.
                sources = [v["damage"] for v in events if v["type"] in ("aa_tracer","aa_flak")
                           and v["target"] == e["target"] and v["target_group"] == e["target_group"]]
                actual = next(v["damage"] for v in events if v["type"] == "aa" and
                              (v["owner"], v["id"]) == (e["target"], e["target_group"]))
                stats["fighter_aa_hp"] += actual*e["damage"]/sum(sources)
                stats["fighter_fire_seconds"] += 1
        if tick and not strike.airborne and not arsenal.shots:
            break
    else:
        raise RuntimeError(f"Unresolved attack: {kind,hull,screen,initial_hp,course,strike.state}")
    if guard is not None and guard.ammo != FIGHTER_AMMO - stats["fighter_fire_seconds"]:
        raise RuntimeError("Fighter ammunition ledger differs from the referee")
    if abs(initial_hp-strike.hp-sum(stats[p+"_aa_hp"] for p in ("dive","outbound","return"))) > 2e-5:
        raise RuntimeError("Approach, dive and return AA totals differ from the surviving squadron's HP")
    lost_before_release = not released and strike.state == "lost"
    return dict(kind=kind, hull=hull, screen=screen, initial_air_hp=initial_hp, course=course,
                released=int(released), target_hits=stats["target_hits"], other_hits=stats["other_hits"],
                entered_dive=int(entered_dive), lost_in_dive=int(entered_dive and lost_before_release),
                pre_dive_loss=int(not entered_dive and lost_before_release),
                outbound_aa_hp=round(stats["outbound_aa_hp"],6), dive_aa_hp=round(stats["dive_aa_hp"],6),
                return_aa_hp=round(stats["return_aa_hp"],6),
                damage=round(target.max_hp-target.hp,6), damage_fraction=round(1-target.hp/target.max_hp,6),
                returned=int(strike.state=="ready"), air_hp_lost=round(initial_hp-strike.hp,6),
                fighter_aa_hp=round(stats["fighter_aa_hp"],6), fighter_fire_seconds=stats["fighter_fire_seconds"])


def main():
    raw = [trial(role,hull,screen,hp,course) for role,hull,screen,hp,course in
           product(("bomber","torpedo"), TARGETS, SCREENS, (30,10), COURSES)]
    base = preset_design("cve",6)
    dry = quote(dict(base,modules=[]),6).price
    costs = {}
    for role in ("fighter","bomber","torpedo"):
        module = "hangar_"+role
        costs[role] = dict(module=MODULES[module].price, marginal_on_cve=quote(dict(base,modules=[module]),6).price-dry)
    pool = defaultdict(list)
    for r in raw:
        pool[r["kind"],r["hull"],r["screen"],r["initial_air_hp"]].append(r)
    summary = []
    for (role,hull,screen,hp), rows in pool.items():
        record = dict(kind=role,hull=hull,screen=screen,initial_air_hp=hp,trials=len(rows))
        record.update({k:round(mean(r[k] for r in rows),5) for k in
                       ("entered_dive","lost_in_dive","pre_dive_loss","outbound_aa_hp","dive_aa_hp","return_aa_hp",
                        "released","target_hits","damage","damage_fraction","returned","air_hp_lost",
                        "fighter_aa_hp","fighter_fire_seconds")})
        record["target_hp_per_1000_marginal"] = round(1000*record["damage"]/costs[role]["marginal_on_cve"],5)
        summary.append(record)
    sweep = []
    scenarios = ((0,False),(400,False),(400,True),(600,True),(800,True),(1000,True))
    for (distance,dive), hull in product(scenarios, TARGETS):
        rows = [trial("torpedo", hull, "alone", 30, course, distance,dive) for course in COURSES]
        sweep.append(dict(arming_distance=distance,torpedo_dive=dive,hull=hull,trials=len(rows),
                          hits=sum(r["target_hits"] for r in rows),
                          mean_damage=round(mean(r["damage"] for r in rows),5)))
    sources = ("air_wing_trials.py","aviation.py","weapons.py","simulation.py","design.py")
    save(dict(meta=dict(rules=6, courses=COURSES, source_sha256={s:sha256((HERE/s).read_bytes()).hexdigest()
              for s in sources}), costs=costs, arming_sweep=sweep, summary=summary, games=raw),
         HERE/"results/v6/air-wing-trials.json")


if __name__ == "__main__":
    main()
