"""Paired V6 arena trials that isolate the strong controller's response to a torpedo volley."""
import argparse
import hashlib
import json
from pathlib import Path
from copy import copy
from tempfile import TemporaryDirectory
import time

if __package__:
    from .fleet import FleetGame
    from .match import Player, resolve_player
    from .protocol import fleet_intro, fleet_observation
    from .simulation import HULLS, HZ, Spawn
else:
    from fleet import FleetGame
    from match import Player, resolve_player
    from protocol import fleet_intro, fleet_observation
    from simulation import HULLS, HZ, Spawn


HERE = Path(__file__).resolve().parent
SECONDS = 18


def trial(exe, hull, distance, offset, show_tracks):
    game = FleetGame("ffa", [hull, "dd"], rules_version=6, seed=77)
    # Open water separates the helm response from island navigation and gunnery.
    # The passive second seat owns one pre-positioned, ordinary five-tube DD salvo.
    game.islands = ()
    game.spawns = [Spawn(48000, 60000, 0), Spawn(110000, 100000, 180)]
    for ship, spawn in zip(game.ships, game.spawns):
        ship.x = ship.prev_x = spawn.x
        ship.y = ship.prev_y = spawn.y
        ship.heading = spawn.heading
    runner = game.ships[0]
    runner.vx = runner.hull.cruise * .9
    runner.throttle = 81
    release = copy(game.ships[1])
    release.x, release.y = runner.x + distance, runner.y + offset
    game.arsenal.fire(0, 1, release, 0, "TORP", runner.x, release.y)
    assert len(game.arsenal.shots) == 5
    game.update_contacts()

    impacts = []
    first_rudder = None
    with TemporaryDirectory() as work:
        bot = Player(exe, work)
        try:
            for _ in range(SECONDS * HZ):
                obs = game.observe(0)
                if not show_tracks:
                    obs["projectiles"] = []
                wire = fleet_observation(obs)
                if game.tick == 0:
                    wire = fleet_intro(game.metadata(), 0, HULLS) + wire
                bot.requests.put((wire, b""))
                action = bot.action(game.tick, time.monotonic() + 3)
                if first_rudder is None and abs(action["rudder"]) >= 15:
                    first_rudder = game.tick
                game.step([action, {}])
                impacts.extend(game.tick for event in game.events
                               if event["type"] == "hit" and event["ammo"] == "TORP" and event["target"] == 0)
                if game.result:
                    break
        finally:
            bot.close()
    return dict(hit_ticks=impacts, hits=len(impacts), hp=runner.hp, max_hp=runner.max_hp,
                alive=runner.hp > 0, first_rudder_15_degrees=first_rudder,
                end_tick=game.tick, end_x=runner.x, end_y=runner.y)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "results/v6/counters-evasion.json")
    args = parser.parse_args()
    _, exe = resolve_player("strong")
    rows = []
    for hull in ("cl", "bb"):
        for distance in (5200, 6800, 8400, 10000, 11600):
            for offset in (-180, 0, 180):
                rows.append(dict(hull=hull, distance=distance, offset=offset,
                                 visible=trial(exe, hull, distance, offset, True),
                                 hidden=trial(exe, hull, distance, offset, False)))
    sources = ("strong.cpp", "baseline.cpp", "warship.hpp", "design.py", "weapons.py", "simulation.py",
               "fleet.py", "protocol.py", "evasion_probe.py")
    game = FleetGame("ffa", ["cl", "dd"], rules_version=6, seed=77)
    speed = game.arsenal.racks[1][0][0].torpedo_speed
    data = dict(rules_version=6, seconds=SECONDS, tick_hz=HZ, firing_seed=77, torpedo_speed=speed,
                scenario="Open-water search course. One DD five-tube salvo. Only the projectile observation varies.",
                strong_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                source_sha256={name: hashlib.sha256((HERE / name).read_bytes()).hexdigest() for name in sources},
                pairs=rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"{len(rows)} paired scenarios -> {args.output}")


if __name__ == "__main__":
    main()
