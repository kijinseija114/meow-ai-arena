"""Sixth-edition shipyard, live loadouts, and hit-radius compatibility."""
from fractions import Fraction
import math
import unittest

if __package__:
    from .aviation import SHIP_AA
    from .design import catalog, preset_design, quote, weight_factors
    from .fleet import FleetGame
    from .simulation import Game, HULLS, HULLS_V6
    from .weapons import BOMB, SMALL, TORPEDO, Shot
else:
    from aviation import SHIP_AA
    from design import catalog, preset_design, quote, weight_factors
    from fleet import FleetGame
    from simulation import Game, HULLS, HULLS_V6
    from weapons import BOMB, SMALL, TORPEDO, Shot


class V6DesignTests(unittest.TestCase):
    def test_coefficients_interpolate_in_every_band_and_drop_after_sixty(self):
        # Percentages of displacement, stock firing rate, stock HP.
        cases = ((0, 120, 110), (15, 110, 105), (30, 100, 100), (35, 100, 100),
                 (40, 100, 100), (45, 92.5, 95), (50, 85, 90), (55, 72.5, 70),
                 (60, 60, 50), (60.0001, 50, 50), (90, 50, 50))
        for share, fire, structure in cases:
            with self.subTest(percent=share):
                observed = weight_factors(Fraction(str(share))/100)
                self.assertEqual(observed, (Fraction(str(fire))/100, Fraction(str(structure))/100))

    def test_overloaded_blueprints_keep_budget_checks_and_affect_actual_firing(self):
        # DD frame 47 plus engine 85 gives 132 unloaded units.
        raw = dict(hull="dd", power=10, radar=0, control=0, integration=0, armor=0, compartments=0,
                   modules=["torpedo3"]*22)  # 198 / 330 = 60%
        q = quote(raw, 6)
        self.assertEqual((q.weapon_share, q.fire_rate_factor, q.structure_factor), (0.6, 0.6, 0.5))
        self.assertEqual(q.mounts[0][0].reload, math.ceil(TORPEDO.reload/Fraction(3, 5)))
        with self.assertRaisesRegex(ValueError, "40%"):
            quote(raw, 5)
        with self.assertRaisesRegex(ValueError, "budget"):
            FleetGame("ffa", ["dd","dd"], designs=[raw, None], budget=q.price-1, rules_version=6)

        game = FleetGame("ffa", ["dd","dd"], designs=[raw, None], budget=q.price, rules_version=6)
        shooter, opponent = game.ships
        shooter.x, shooter.y = 40_000, 50_000
        opponent.x, opponent.y = 42_000, 50_000
        game.islands = ()
        self.assertEqual(shooter.hp, q.hull.hp)
        self.assertEqual(game.observe(0)["self"]["max_hp"], q.hull.hp)
        orders = [dict(weapon=0, ammo="TORP", target_x=opponent.x, target_y=opponent.y), {}]
        for _ in range(shooter.hull.delay + 1):
            game.step(orders)
        self.assertEqual(game.observe(0)["mounts"][0]["remaining"], q.mounts[0][0].reload-1)
        self.assertEqual(len(game.arsenal.shots), 3)
        self.assertTrue(all(shot.state(game.tick)[2] == 0 for shot in game.arsenal.shots))
        hits = []
        for _ in range(6*20):
            game.step([{}, {}])
            hits.extend(e for e in game.events if e["type"] == "hit")
        self.assertEqual([e["damage"] for e in hits], [opponent.max_hp/4]*3)
        self.assertEqual(quote(dict(raw, modules=raw["modules"]+["light1"]),6).fire_rate_factor, 0.5)

    def test_seven_presets_and_legacy_versions(self):
        old, current = catalog(), catalog(6)
        self.assertEqual(set(old["presets"]), set(HULLS))
        self.assertEqual(set(current["presets"])-set(old["presets"]), {"cl","bc"})
        self.assertEqual(old["budgets"], current["budgets"])
        self.assertEqual(FleetGame("ffa", ["dd","dd"]).metadata()["rules_version"], 4)
        self.assertEqual(FleetGame("ffa", ["dd","dd"], designs=[None]*2).metadata()["rules_version"], 5)
        with self.assertRaises(ValueError):
            Game(kinds=("cl","bc"))
        with self.assertRaises(ValueError):
            preset_design("cl", 5)
        old_ca = quote(preset_design("ca"))
        new_ca = quote(preset_design("ca"), 6)
        self.assertEqual(old_ca.hull, HULLS["ca"])
        self.assertEqual(old_ca.price, new_ca.price)
        self.assertGreater(new_ca.hull.hp, old_ca.hull.hp)
        self.assertNotIn("fire_rate_factor", old_ca.to_dict())
        self.assertLess(new_ca.mounts[0][0].reload, old_ca.mounts[0][0].reload)
        self.assertEqual(quote({"hull":"ca","modules":[]},6).structure_factor, 1.1)
        for k in ("cl","bc"):
            with self.subTest(hull=k):
                q = quote(preset_design(k,6),6)
                self.assertEqual(q.hull.hp, round(HULLS_V6[k].hp*q.structure_factor,1))
                self.assertEqual(q.hull.armor, HULLS_V6[k].armor)
                self.assertEqual(q.hull.cruise, HULLS_V6[k].cruise)
        team = FleetGame("team", ["dd","cl","ca","bc","bb"]*2, rules_version=6)
        self.assertEqual(team.metadata()["rules_version"], 6)
        self.assertEqual(team.spend[0], team.spend[1])
        self.assertEqual(team.ships[1].radius, 500)
        self.assertEqual(team.ships[3].radius, 630)
        self.assertEqual([m["kind"] for m in team.observe(1)["mounts"]].count("medium"),3)
        self.assertEqual([m["kind"] for m in team.observe(3)["mounts"]].count("heavy"),3)
        self.assertEqual((SHIP_AA["cl"], SHIP_AA["bc"]), (0.2, 0.35))

    def test_new_hulls_defend_against_aircraft_while_afloat(self):
        for kind in ("cl", "bc"):
            with self.subTest(hull=kind):
                game = FleetGame("ffa", ["cv",kind], rules_version=6)
                carrier, defender = game.ships
                carrier.x, carrier.y = 60_000, 60_000
                defender.x, defender.y = 64_000, 60_000
                game.islands = ()
                events = []
                for tick in range(61):
                    game.step([{"launch": 0} if tick == 0 else {}, {}])
                    events.extend(game.events)
                self.assertTrue(any(e["type"] == "aa_flak" and e["owner"] == 1 for e in events))
                self.assertLess(game.observe(0)["hangar"][0]["hp"], 30)

    def test_scaled_hits_are_used_for_all_projectiles_and_only_for_hits(self):
        for weapon, ammo in ((SMALL,"HE"), (BOMB,"HE"), (TORPEDO,"TORP")):
            for scale in (1.0, 1.15):
                with self.subTest(weapon=weapon.kind, scale=scale):
                    game = FleetGame("ffa", ["cl","bc"], rules_version=6, hit_scale=scale)
                    a, b = game.ships
                    a.x, a.y = 50_000, 50_000
                    b.x = b.prev_x = 51_000
                    b.y = b.prev_y = a.y+math.ceil(1.1*b.radius)
                    shot = Shot(0,0,0,weapon,ammo,0,a.x,a.y,1000,0,1,1000)
                    game.arsenal.shots.append(shot)
                    event = game.arsenal.advance(1,game.ships,[])[0]
                    self.assertEqual(event["type"], "hit" if scale > 1.0 else "splash")
                    self.assertEqual(b.radius, 630)
                    self.assertEqual(game.metadata()["hit_scale"], scale)
        for v in (0, -1, True, float("nan"), float("inf")):
            with self.subTest(hit_scale=v), self.assertRaises(ValueError):
                FleetGame("ffa", ["cl","bc"], rules_version=6, hit_scale=v)
        with self.assertRaisesRegex(ValueError, "edition 6"):
            FleetGame("ffa", ["dd","bb"], rules_version=5, hit_scale=1.15)

    def test_oversize_designs_respect_actual_spawn_geometry(self):
        flotilla = dict(hull="cv", modules=["heavy3"]*800)
        game = FleetGame("team", ["cv"]*10, designs=[flotilla]*10, budget=10**8, rules_version=6)
        for ship in game.ships[:5]:
            self.assertGreater(ship.radius, 2200)
            self.assertTrue(2000 <= ship.x <= 14_000 and 2000 <= ship.y <= 14_000)
        huge = dict(hull="cv", modules=["heavy3"]*16_000, armor=10, compartments=200)
        self.assertGreater(quote(huge, 6).hull.radius, 10_000)
        with self.assertRaisesRegex(ValueError, "map edge"):
            FleetGame("ffa", ["cv","dd"], designs=[huge,None], budget=10**9, rules_version=6)


if __name__ == "__main__":
    unittest.main()
