"""Check persistent objective ownership and the optional progress packet end to end."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

if __package__:
    from .build import compile_cpp
    from .fleet import CAPTURE_TICKS, FleetGame, HZ
    from .match import Player
    from .protocol import fleet_intro, fleet_observation, point_observation
    from .simulation import HULLS
else:
    from build import compile_cpp
    from fleet import CAPTURE_TICKS, FleetGame, HZ
    from match import Player
    from protocol import fleet_intro, fleet_observation, point_observation
    from simulation import HULLS


def step(game, count=1):
    for _ in range(count):
        game.step([{} for _ in game.ships])


def position(game, seat, point, offset=0):
    ship = game.ships[seat]
    ship.x, ship.y = point["x"] + offset, point["y"]


def leave(game, seat):
    spawn = game.spawns[seat]
    game.ships[seat].x, game.ships[seat].y = spawn.x, spawn.y


class PersistentObjectiveTests(unittest.TestCase):
    def setUp(self):
        self.game = FleetGame("team", ["dd"]*10, rules_version=6)

    def test_take_hold_block_and_recapture(self):
        g = self.game
        p = g.points[0]
        position(g, 0, p, -1000)
        position(g, 1, p, 1000)
        step(g, CAPTURE_TICKS-1)
        self.assertEqual((p["owner"], p["capture_ticks"], p["capturing_team"], g.team_scores),
                         (-1, CAPTURE_TICKS-1, 0, [0, 0]))
        step(g)
        self.assertEqual(g.events, [
            dict(type="capture", team=0, point=p["id"], x=p["x"], y=p["y"]),
            dict(type="score", team=0, point=p["id"], x=p["x"], y=p["y"], points=10),
        ])
        leave(g, 0)
        leave(g, 1)
        step(g, HZ)
        self.assertEqual((p["owner"], p["capturing_team"], p["score_blocked"], g.team_scores),
                         (0, -1, False, [20, 0]))
        position(g, 5, p)
        step(g, 5*HZ)
        self.assertEqual((p["contested"], p["score_blocked"], p["capture_ticks"], g.team_scores),
                         (False, True, 5*HZ, [20, 0]))
        position(g, 0, p, -1000)
        step(g, 3*HZ)
        self.assertEqual((p["contested"], p["capture_ticks"], g.team_scores), (True, 5*HZ, [20, 0]))
        leave(g, 0)
        step(g, CAPTURE_TICKS-5*HZ)
        self.assertEqual((p["owner"], p["capture_ticks"], p["score_blocked"], g.team_scores),
                         (1, 0, False, [20, 10]))
        self.assertEqual(g.observe(0)["points"], g.observe(5)["points"])
        self.assertEqual(g.frame()["points"], g.observe(0)["points"])

    def test_abandoned_attempt_resets_including_mid_tick_forfeit(self):
        g = self.game
        p = g.points[0]
        position(g, 0, p)
        step(g, 8)
        position(g, 5, p, 1000)
        step(g)
        tick = g.tick
        g.forfeit([0])
        self.assertEqual(g.tick, tick)
        self.assertEqual((p["owner"], p["contested"], p["capturing_team"], p["capture_ticks"]),
                         (-1, False, 1, 0))
        step(g)
        self.assertEqual(p["capture_ticks"], 1)
        leave(g, 5)
        step(g)
        self.assertEqual((p["capturing_team"], p["capture_ticks"]), (-1, 0))
        position(g, 5, p, p["radius"])
        step(g, CAPTURE_TICKS-1)
        self.assertEqual((p["owner"], p["capture_ticks"]), (-1, CAPTURE_TICKS-1))
        step(g)
        self.assertEqual(p["owner"], 1)

    def test_third_owned_point_wins_even_with_an_unguarded_challenged_point(self):
        g = self.game
        a, b, c = g.points
        position(g, 0, a)
        position(g, 1, b)
        step(g, CAPTURE_TICKS)
        leave(g, 1)
        position(g, 0, c)
        step(g, CAPTURE_TICKS-1)
        position(g, 5, a)
        step(g)
        self.assertEqual((g.result["reason"], g.result["winner"]), ("domination", 0))
        self.assertEqual([p["owner"] for p in g.points], [0, 0, 0])
        self.assertTrue(a["score_blocked"])
        self.assertEqual(a["capture_ticks"], 1)
        self.assertFalse(b["score_blocked"])

    def test_strong_captures_from_cruise_in_light_and_heavy_hulls(self):
        exe = compile_cpp(Path(__file__).with_name("strong.cpp"))
        for hull in ("dd", "bb"):
            with self.subTest(hull=hull), tempfile.TemporaryDirectory() as tmp:
                g = FleetGame("team", [hull]+["dd"]*9, rules_version=6)
                p, ship = g.points[0], g.ships[0]
                # Seat zero sails the A lane from this deployment. Start it at
                # cruising speed on a clear approach; other ships remain in spawn.
                ship.x, ship.y, ship.heading = p["x"], p["y"]-9000, 90
                ship.vy, ship.throttle = ship.hull.cruise*.9, 90
                g.islands = ()
                g.update_contacts()
                intro = fleet_intro(g.metadata(), 0, HULLS)
                bot = Player(exe, tmp, offer_points=True)
                try:
                    while g.tick < 60*HZ and p["owner"] < 0:
                        obs = g.observe(0)
                        packet = (intro if g.tick == 0 else b"") + fleet_observation(obs)
                        bot.requests.put((packet, point_observation(obs)))
                        action = bot.action(g.tick, time.monotonic()+3)
                        g.step([action]+[{}]*9)
                finally:
                    bot.close()
                self.assertEqual(p["owner"], 0)

    def test_v6_progress_negotiated_per_player_with_old_wire_fallback(self):
        g = self.game
        position(g, 0, g.points[0])
        intro = fleet_intro(g.metadata(), 0, HULLS)
        initial = g.observe(0)
        step(g)
        next_obs = g.observe(0)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, WARSHIP_POINT_PROGRESS="1"):
            new = Path(tmp, "progress.cpp")
            new.write_text('''
#include "warship.hpp"
struct Check {
    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        a.throttle = o.points[0].capture_required;
        a.target_x = o.points[0].capture_ticks;
        a.target_y = o.points[0].capturing_team;
        return a;
    }
};
WARSHIP_MAIN(Check)
''', encoding="utf-8")
            old = Path(tmp, "old.cpp")
            old.write_text('''
#include <iostream>
#include <sstream>
#include <string>
int main() {
    std::string line, tag;
    std::getline(std::cin, line);
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        int tick;
        if (!(in >> tag >> tick) || tag != "F") return 1;
        std::cout << tick << " 0 0 -1 HE 0 -1" << std::endl;
    }
}
''', encoding="utf-8")
            for source, offered, accepted in ((new, True, True), (old, True, False), (new, False, False)):
                with self.subTest(source=source.name, offered=offered):
                    bot = Player(compile_cpp(source), tmp, offer_points=offered)
                    try:
                        for obs in (initial, next_obs):
                            tick = obs["tick"]
                            base = (intro if tick == 0 else b"") + fleet_observation(obs)
                            extension = point_observation(obs) if offered and (not tick or accepted) else b""
                            bot.requests.put((base, extension))
                            action = bot.action(tick, time.monotonic()+3)
                            self.assertEqual(bot.uses_extension, accepted)
                            self.assertEqual((action["throttle"], action["target_x"], action["target_y"]),
                                             (CAPTURE_TICKS, tick, 0 if tick else -1) if accepted else (0, 0, -1))
                    finally:
                        bot.close()
