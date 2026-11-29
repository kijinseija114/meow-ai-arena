"""Exercise the public C++ entry point with the referee's actual multiplayer packets."""
import subprocess
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

if __package__:
    from . import match
    from .build import compile_cpp
    from .fleet import FleetGame
    from .match import fleet_match
    from .protocol import fleet_intro, fleet_observation, read_action
    from .simulation import HULLS
else:
    import match
    from build import compile_cpp
    from fleet import FleetGame
    from match import fleet_match
    from protocol import fleet_intro, fleet_observation, read_action
    from simulation import HULLS


class FleetProtocolTests(unittest.TestCase):
    def test_v6_rejects_legacy_air_handshake_as_first_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "legacy_marker.cpp")
            source.write_text(r'''
#include <iostream>
#include <string>
int main() {
    std::string line;
    std::getline(std::cin, line);  // match intro
    std::getline(std::cin, line);  // tick zero
    std::cout << "AIR/3\n0 0 0 -1 HE 0 0\n" << std::flush;
}
''', encoding="utf-8")
            _, result = fleet_match("ffa", [source, "template"], ["dd", "ca"], rules_version=6, seed=7)
        self.assertEqual(result["faults"], {0: "invalid action at tick 0"})
        self.assertEqual((result["tick"], result["winner"]), (0, 1))

    def test_input_grace_is_v5_only_and_measured_for_each_seat(self):
        # Padding is valid whitespace to the real SDK. Vary just the packet size
        # between seats, leaving them with identical decoding and decision logic.
        def padded(obs):
            payload = fleet_observation(obs)
            if obs["tick"] == 1 and obs["self"]["seat"] == 0:
                return payload[:-1] + b" " * (768*1024) + b"\n"
            return payload

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "timed.cpp")
            source.write_text('''
#include "warship.hpp"
#include <chrono>
#include <thread>
struct Timed {
    warship::Action decide(const warship::Obs& o) {
        if (o.tick == 1) std::this_thread::sleep_for(std::chrono::milliseconds(330));
        return {};
    }
};
WARSHIP_MAIN(Timed)
''', encoding="utf-8")
            with patch.object(match, "fleet_observation", side_effect=padded):
                for edition in (4,5):
                    with self.subTest(edition=edition):
                        _, r = fleet_match("ffa", [source]*2, ["dd"]*2, seed=7, step_ms=125,
                                           designs=[None,None] if edition == 5 else None)
                        self.assertEqual(r["tick"], 1)
                        expected = {1} if edition == 5 else {0, 1}
                        self.assertEqual(r["faults"], {i: "response timed out" for i in expected})
                        self.assertEqual(r["winner"], 0 if edition == 5 else -1)

    def test_cpp_view_of_two_fleets_and_deck(self):
        game = FleetGame("team", list(HULLS)*2, placements={9: {"x": 52000, "y": 56500}})
        seat = 3
        start = fleet_intro(game.metadata(), seat, HULLS) + fleet_observation(game.observe(seat))
        game.ships[5].x, game.ships[5].y = 13000, 14000
        game.arsenal.fire(0, 0, game.ships[0], 0, "TORP", 28000, 13000)
        game.arsenal.fire(0, 5, game.ships[5], 0, "TORP", 37000, 14000)
        game.step([{} for _ in game.ships])
        packet = start + fleet_observation(game.observe(seat))
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "inspect.cpp")
            source.write_text('''
#include "warship.hpp"
#include <cstdlib>
struct Inspect {
    void init(const warship::GameInfo& g) {
        if (g.seat != 3 || g.mode != "team" || g.teams.size() != 10 || g.spawns[9].x != -1 ||
            g.spawns[4].x < 0 || g.deployment.size() != 2 || g.objectives.size() != 3 ||
            g.air_detection != 4000 || g.delay[3] != 20 || g.capture_goal != 1000 ||
            g.point_award != 10 || g.stalemate_ticks != 6000 || g.friendly(-1)) std::exit(2);
    }
    warship::Action decide(const warship::Obs& o) {
        if (o.contacts.size() != 10 || o.self.seat != 3 || o.scores.size() != 2 ||
            o.points.size() != 3 || o.hangar.size() != 3 || o.hangar[0].ammo != 30 ||
            o.hangar[0].deck_position != -1 || o.hangar[0].deck_order != "none") std::exit(3);
        for (int i=0; i<5; ++i)
            if (!o.contacts[i].visible || o.contacts[i].ship.team != 0) std::exit(4);
        if (o.tick == 0 && (o.visible || o.contacts[9].ship.seat != -1)) std::exit(5);
        if (o.tick == 1) {
            bool friendly=false, enemy=false;
            for (const auto& p : o.projectiles) {
                if (p.owner == 0 && p.friendly) friendly=true;
                if (p.owner == 5 && !p.friendly) enemy=true;
            }
            if (!friendly || !enemy || !o.contacts[5].visible || o.enemy.seat != 5) std::exit(6);
        }
        warship::Action a; a.launch = 1; return a;
    }
};
WARSHIP_MAIN(Inspect)
''', encoding="utf-8")
            proc = subprocess.run([str(compile_cpp(source))], input=packet, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0)
        lines = proc.stdout.splitlines()
        self.assertEqual([read_action(line, i)["launch"] for i, line in enumerate(lines)], [1, 1])

    def test_failure_removes_only_its_ship_and_replay_ends_at_final_tick(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp, "fails.cpp")
            source.write_text('''
#include "warship.hpp"
#include <cstdlib>
struct Bad {
    warship::Action decide(const warship::Obs& o) {
        if (o.tick == o.self.seat*2) std::exit(1);
        return {};
    }
};
WARSHIP_MAIN(Bad)
''', encoding="utf-8")
            replay = Path(tmp, "fault.json")
            _, result = fleet_match("ffa", [source, source, "template"], ["dd"]*3, seed=9, replay=replay)
            frames = json.loads(replay.read_bytes())["frames"]
        self.assertEqual((result["winner"], result["tick"], set(result["faults"])), (2, 2, {0, 1}))
        self.assertEqual(frames[-1]["alive"], [False, False, True])
        ticks = [f["tick"] for f in frames]
        self.assertEqual(ticks, sorted(set(ticks)))
        self.assertEqual(sum(e["type"] == "sink" for f in frames for e in f["events"]), 2)
