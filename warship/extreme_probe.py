"""Controlled sixth-edition mechanism probes for the player-submitted blueprints.

Run from the repository root with python -m warship.extreme_probe.
Fixtures isolate one decision or mechanism at a time; they are not scored matches.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from .design import preset_design, quote
from .extreme_fixtures import designs
from .fleet import FleetGame, HZ
from .match import Player, resolve_player
from .protocol import fleet_intro, fleet_observation, point_observation
from .simulation import HULLS
from .weapons import V6_BOMB, HEAVY, MEDIUM, SMALL, TORPEDO, V6_GUNS, _damage


def team_fixture(blue, *, distance=None, enemy=None):
    roster = [blue, *[preset_design("dd", 6) for _ in range(9)]]
    roster[5] = enemy or preset_design("bb", 6)
    game = FleetGame("team", [b["hull"] for b in roster], designs=roster,
                     budget=29943, seed=1, rules_version=6)
    game.islands = ()
    if distance is not None:
        game.ships[0].x, game.ships[0].y, game.ships[0].heading = 24500, 30000, 0
        game.ships[5].x, game.ships[5].y = 24500 + distance, 30000
    game.update_contacts()
    return game


def orders(game, policy, bot, intro):
    if policy == "strong":
        obs = game.observe(0)
        packet = (intro if game.tick == 0 else b"") + fleet_observation(obs)
        bot.requests.put((packet, point_observation(obs)))
        return bot.action(game.tick, monotonic() + 10)
    return {"launch": game.tick, "weapon": game.tick, "ammo": "TORP",
            "target_x": game.ships[5].x, "target_y": game.ships[5].y}


def cadence(blue, policy, mode, exe, distance=None):
    game = team_fixture(blue, distance=distance)
    deck = mode == "deck"
    slots = len(game.aviation.groups[0] if deck else game.arsenal.racks[0])
    intro = fleet_intro(game.metadata(), 0, HULLS)
    elapsed = []
    observed_group_ids = set()
    with TemporaryDirectory() as tmp:
        bot = Player(exe, tmp, offer_points=True) if policy == "strong" else None
        try:
            while not game.result and game.tick < HZ * (180 if deck else 16):
                cmd = orders(game, policy, bot, intro)
                if deck and policy == "strong" and cmd.get("group", -1) >= 0:
                    observed_group_ids.add(cmd["group"])
                keys = ("launch",) if deck else ("weapon", "ammo", "target_x", "target_y")
                game.step([{k: cmd[k] for k in keys if k in cmd}] + [{}] * 9)
                # Stationary range targets must survive the complete launcher sequence.
                # For this scheduling test only, remove rounds immediately after muzzle exit.
                game.arsenal.shots.clear()
                for e in game.events:
                    if e["type"] == ("launch" if deck else "fire") and e["owner"] == 0:
                        elapsed.append({"time_s": (game.tick - 1)/HZ,
                                        "slot": e["id" if deck else "weapon"], "count": e["count"]})
                if len(elapsed) == slots and (not deck or policy != "strong" or len(observed_group_ids) == slots):
                    break
        finally:
            if bot:
                bot.close()
    if deck and policy == "strong":
        return {"events": elapsed, "airborne_group_ids_addressed_by_strong": sorted(observed_group_ids)}
    return {"events": elapsed}


def straight_to_center(blue):
    enemy = preset_design("dd", 6)
    game = FleetGame("ffa", [blue["hull"], "dd"], designs=[blue, enemy], rules_version=6)
    game.islands = ()
    ship, dummy = game.ships
    # Keep the opponent safely away from the tested route until the hard time limit.
    dummy.x, dummy.y = 60000, 62500
    first_storm = None
    while not game.result and abs(ship.x-60000) > 3000:
        game.step([{"throttle": 100}, {}])
        if first_storm is None and any(e["type"] == "storm" and e["target"] == 0 for e in game.events):
            first_storm = game.tick/HZ
    return {"first_storm_s": first_storm, "end_s": game.tick/HZ,
            "reached_final_safe_square": abs(ship.x-60000) <= 3000,
            "end_distance_to_center_m": abs(ship.x-60000),
            "hp_remaining": ship.hp, "max_hp": ship.max_hp}


def collision(blue):
    game = team_fixture(blue, distance=3000)
    attacker, target = game.ships[0], game.ships[5]
    attacker.x = target.x - target.radius - attacker.radius - 4
    attacker.heading, attacker.throttle, attacker.vx = 0, 100, attacker.hull.cruise
    game.step([{"throttle": 100}] + [{}] * 9)
    return [{"target": "DD" if e["target"] == 0 else "preset BB", "damage": e["damage"],
             "max_hp": game.ships[e["target"]].max_hp, "closing_mps": e["closing_speed"]}
            for e in game.events if e["type"] == "collision"]


def armor_damage(blue, distance=6000):
    ship = team_fixture(blue).ships[0]
    return {"distance_m": distance, "max_hp": ship.max_hp, "armor": ship.armor,
            "per_hit": {
                **{w.kind: {a: _damage(V6_GUNS[w], a, distance, ship) for a in ("AP", "HE")}
                   for w in (SMALL, MEDIUM, HEAVY)},
                "bomb": _damage(V6_BOMB, "HE", distance, ship),
                "torpedo": _damage(TORPEDO, "TORP", distance, ship)}}


def armor_thresholds():
    target = team_fixture(preset_design("bb", 6)).ships[0]
    result = []
    for armor in (5, 6, 7, 8, 9, 10):
        target.armor = armor
        result.append({"armor": armor,
                       "near_medium_ap": _damage(V6_GUNS[MEDIUM], "AP", 1, target),
                       "near_heavy_he": _damage(V6_GUNS[HEAVY], "HE", 1, target),
                       "heavy_ap_at_1m_9km_18km_27km":
                           [_damage(V6_GUNS[HEAVY], "AP", d, target) for d in (1, 9000, 18000, 27000)]})
    return result


def partial_air_group(blue, enemy, count):
    game = team_fixture(blue, distance=6000, enemy=enemy)
    target, group = game.ships[5], game.aviation.groups[0][0]
    # Start at the already-committed release gate; only effects of attrition on
    # the payload are being compared. Both formations face the same still target.
    group.hp, group.payload = count*5, 1
    group.x, group.y = target.x-1200, target.y
    group.aim, group.goal, group.drop_heading = (target.x, target.y), (group.x, group.y), 0
    group.state, group.dive_elapsed = "dive", group.dive_ticks
    if group.kind == "bomber":
        group.x, group.y = group.aim
    fires, hits = [], []
    for _ in range(5*HZ):
        game.step([{} for _ in range(10)])
        for e in game.events:
            if e["type"] == "fire" and e["owner"] == 0:
                fires.append(e["count"])
            if e["type"] == "hit" and e["target"] == 5:
                hits.append(e["damage"])
    return {"airframes_at_release": count, "shots": sum(fires), "hit_damage": hits}


def main():
    blueprints = designs()
    exe = resolve_player("strong")[1]
    output = {
        "rules_version": 6,
        "clock": "seconds at 20 Hz; launch and fire times use the referee's execution tick",
        "stationary_tests": "Only ship weapon or deck commands forwarded; all projectiles removed after firing; no aircraft retask, recovery, interception, or helm commands.",
        "deck": {name: {policy: cadence(blueprints[name], policy, "deck", exe)
                        for policy in ("strong", "prequeued")} for name in ("风筝", "平均cv玩家")},
        "surface": {f"{name} @ {distance}m": {policy: cadence(blueprints[name], policy, "surface", exe, distance)
                                             for policy in policies}
                    for name, distance, policies in (("我顶死你", 3000, ("strong", "prequeued")),
                                                     ("我顶死你", 5000, ("strong", "prequeued")),
                                                     ("叠甲", 5000, ("strong",)))},
        "armor": {name: armor_damage(blueprints[name]) for name in ("叠甲", "龟")},
        "armor_thresholds": armor_thresholds(),
        "changed_armor_quotes": {
            name: {str(a): {"price": q.price, "hp": q.hull.hp, "cruise_mps": q.hull.cruise}
                   for a in (4, 6, 8, 10)
                   for q in [quote({**blueprints[name], "armor": a}, 6)]}
            for name in ("叠甲", "龟")},
        "airframes_at_release_vs_turtle": {
            name: [partial_air_group(blueprints[name], blueprints["龟"], count) for count in (1, 6)]
            for name in ("风筝", "平均cv玩家")},
        "collision": collision(blueprints["我顶死你"]),
        "straight_to_center": {name: straight_to_center(blueprints[name]) for name in ("叠甲", "龟")},
        "pursuit": {name: {"cruise_mps": q.hull.cruise, "turn_deg_per_s": q.hull.turn_rate,
                           "helm_delay_s": q.hull.delay/HZ, "search_m": q.hull.search}
                    for name, q in ((b["name"], quote(b, 6)) for b in
                                    (blueprints["你跑不过我信不信"], preset_design("bc", 6), preset_design("dd", 6)))},
    }
    path = Path(__file__).parent / "results/v6/extreme-probes.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
