"""Sixth-edition sensor boundaries and target information at the player interface."""
from pathlib import Path
import subprocess
import tempfile
import unittest

if __package__:
    from .build import compile_cpp
    from .design import preset_design, quote
    from .fleet import FleetGame
    from .protocol import fleet_intro, fleet_observation
    from .render import observed
    from .simulation import HULLS_V6, Island
else:
    from build import compile_cpp
    from design import preset_design, quote
    from fleet import FleetGame
    from protocol import fleet_intro, fleet_observation
    from render import observed
    from simulation import HULLS_V6, Island


class VisibilityTests(unittest.TestCase):
    def test_stock_and_custom_radar_ranges(self):
        old = dict(dd=30000, cl=34000, ca=37000, bc=41000, bb=45000, cve=37000, cv=45000)
        for kind, radius in old.items():
            with self.subTest(kind=kind):
                preset = preset_design(kind, 6)
                self.assertEqual(quote(preset, 6).hull.search, radius // 4)
                for level in (0, 10):
                    search = quote(dict(preset, radar=level), 6).hull.search
                    self.assertEqual(search, (radius + 2500*(level-preset["radar"])) // 4)

    def test_team_contact_includes_displacement_and_only_updates_hp_on_detection(self):
        kinds = ["dd"]*9 + ["bb"]
        game = FleetGame("team", kinds, rules_version=6)
        game.islands = []
        scout, target, small = game.ships[4], game.ships[9], game.ships[5]
        scout.x, scout.y = 40000, 20000
        target.x, target.y = 47501, 20000
        small.x, small.y = 47500, 20000
        game.update_contacts()
        packet = fleet_intro(game.metadata(), 0, HULLS_V6) + fleet_observation(game.observe(0))
        self.assertIsNone(game.observe(0)["contacts"][9])
        self.assertLess(game.detection[4][5], game.detection[4][9])
        target.x, target.hp = 47500, 90
        game.tick = 1
        game.update_contacts()
        obs = game.observe(0)
        self.assertFalse(obs["visible"][5])
        self.assertTrue(obs["visible"][9])
        known = obs["contacts"][9]
        self.assertEqual((known["hp"], known["max_hp"], known["displacement"]),
                         (90, target.max_hp, game.quotes[9].mass))
        packet += fleet_observation(obs)
        target.hp = 21
        game.tick = 2
        game.islands = [Island(44000, 20000, 200)]
        game.update_contacts()
        obs = game.observe(0)
        self.assertFalse(obs["visible"][9])
        self.assertEqual((obs["contacts"][9], obs["last_seen"][9]), (known, 1))
        self.assertEqual(game.frame()["ghosts"][0][9], known)
        packet += fleet_observation(obs)
        game.tick = 3
        game.islands = []
        game.update_contacts()
        self.assertEqual(game.observe(0)["contacts"][9]["hp"], 21)
        packet += fleet_observation(game.observe(0))
        # Exercise the actual compile-and-run entry point, including the convenience enemy.
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp, "intel.cpp")
            src.write_text('''
#include "warship.hpp"
#include <cstdlib>
struct Intel {
    warship::Action decide(const warship::Obs& o) {
        const auto& g = warship::info();
        if (g.ship_air_detection != 3750 || g.plane_air_detection != 6000 ||
            g.air_detection != 3000 || g.detection[4] != 7500) std::exit(1);
        const auto& target = o.contacts.at(9);
        if (o.tick == 0) {
            if (target.ship.seat != -1 || o.enemy.seat != -1) std::exit(2);
        } else if (target.ship.displacement != g.designs[9].mass ||
                   target.ship.displacement != o.enemy.displacement || target.ship.max_hp != g.designs[9].hp ||
                   target.ship.hp != (o.tick == 3 ? 21 : 90) || o.enemy.hp != target.ship.hp ||
                   target.visible != (o.tick != 2)) std::exit(3);
        return {};
    }
};
WARSHIP_MAIN(Intel)
''', encoding="utf-8")
            result = subprocess.run([str(compile_cpp(src))], input=packet, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.splitlines()), 4)

    def test_airborne_and_surface_sensors_use_distinct_inclusive_radii(self):
        game = FleetGame("team", ["cve", "dd", "dd", "dd", "dd"]*2, rules_version=6)
        game.islands = []
        scout, enemy = game.aviation.groups[0][0], game.aviation.groups[5][0]
        enemy.state = "hold"
        target = game.ships[5]
        for group in game.aviation.groups[0]:
            with self.subTest(kind=group.kind):
                group.state, group.x, group.y = "hold", 30000, 30000
                for offset in (3000, 3001):
                    target.x, target.y = group.x+offset, group.y
                    game.update_contacts()
                    self.assertEqual(game.observe(1)["visible"][5], offset == 3000)
                for offset in (6000, 6001):
                    enemy.x, enemy.y = group.x+offset, group.y
                    self.assertEqual(any(g["owner"] == 5 for g in game.observe(1)["aircraft"]), offset == 6000)
                group.state = "ready"
        scout.state = "hold"
        for sensor, radius in ((game.ships[0], 3750), (scout, 6000)):
            for offset in (radius+1, radius):
                # No other friendly hull is closer than sensor 0 on this bearing.
                enemy.x, enemy.y = sensor.x-offset, sensor.y
                owners = [g["owner"] for g in game.observe(1)["aircraft"]]
                self.assertEqual(5 in owners, offset == radius)
                self.assertEqual(owners, [g["owner"] for g in game.frame()["plane_visibility"][1]])

    def test_replay_sensor_ranges_in_both_modes_and_legacy_rules(self):
        for mode, size in (("team", 10), ("ffa", 2)):
            for version in (4, 5, 6):
                with self.subTest(mode=mode, version=version):
                    game = FleetGame(mode, ["dd"] * size, rules_version=version)
                    meta = game.metadata()
                    if version == 6:
                        self.assertEqual(meta["air_detection"], 3000)
                        self.assertEqual(meta["air_sight"], {"from_ship": 3750, "from_plane": 6000})
                    else:
                        self.assertEqual(meta["air_detection"], 4000)
                        self.assertEqual((game.aviation.ship_air_range, game.aviation.plane_air_range),
                                         (15000, 8000))

    def test_remote_aa_still_damages_without_revealing_an_enemy_wing(self):
        game = FleetGame("ffa", ["bb", "cve"], rules_version=6)
        a, b = game.ships
        a.x, a.y = 60000, 60000
        b.x, b.y = 95000, 60000
        wing = game.aviation.groups[1][0]
        wing.x, wing.y, wing.state = a.x+10000, a.y, "hold"
        game.update_contacts()
        game.events = game.aviation.advance(20, game.ships)
        self.assertLess(wing.hp, 30)
        self.assertEqual(game.observe(0)["aircraft"], [])
        self.assertTrue(any(e["type"] == "aa_flak" for e in game.events))
        self.assertEqual(observed(game.frame(), "0", game.metadata()["air_sight"])["events"], [])
        self.assertTrue(observed(game.frame(), "all", game.metadata()["air_sight"])["events"])

        # The carrier itself can be spotted farther away than its aircraft.
        # The same observer must not learn an out-of-sight deck operation.
        b.x, b.y = a.x+5000, a.y
        wing.x, wing.y = b.x, b.y
        game.update_contacts()
        self.assertTrue(game.visible[0][1])
        game.events = [wing.event("launch"), wing.event("land")]
        self.assertEqual(observed(game.frame(), "0", game.metadata()["air_sight"])["events"], [])
        wing.x = b.x = a.x+3750
        game.update_contacts()
        game.events = [wing.event("launch"), wing.event("land")]
        self.assertEqual(observed(game.frame(), "0", game.metadata()["air_sight"])["events"], game.events)
