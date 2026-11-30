"""Exercise ship-to-ship impacts through the multiplayer referee's normal tick."""
import math
import unittest

if __package__:
    from .fleet import FleetGame, HZ
    from .simulation import Island
else:
    from fleet import FleetGame, HZ
    from simulation import Island


def place_pair(game, first=0, second=1, speeds=(600, 0), lateral=0):
    game.islands = ()
    a, b = game.ships[first], game.ships[second]
    radius = a.radius + b.radius
    a.x, a.y = 30_000, 30_000
    b.x = a.x + math.ceil(math.sqrt(radius**2 - lateral**2)) + 2
    b.y = a.y + lateral
    for ship, vx in zip((a, b), speeds):
        ship.heading = 0 if vx >= 0 else 180
        ship.vx, ship.vy = vx, 0
    return a, b


def advance(game):
    game.step([{} for _ in game.ships])
    return [e for e in game.events if e["type"] == "collision"]


class CollisionDamageTests(unittest.TestCase):
    def test_touch_each_chart_edge_lights_only_the_contact_and_preserves_hp(self):
        for mode in ("team","ffa"):
            for side, dx, dy in (("west",-1,0),("east",1,0),("south",0,-1),("north",0,1)):
                with self.subTest(mode=mode,side=side):
                    game=FleetGame(mode,["dd"]*(10 if mode=="team" else 2),rules_version=6)
                    ship=game.ships[0]
                    def coordinate(d):
                        return game.size//2 if d==0 else ship.radius+1 if d<0 else game.size-ship.radius-1
                    ship.x,ship.y=coordinate(dx),coordinate(dy)
                    ship.vx,ship.vy=dx*300,dy*300
                    game.step([{} for _ in game.ships])
                    event,=[e for e in game.frame()["events"] if e["type"]=="boundary"]
                    self.assertEqual(event,dict(type="boundary",owner=0,side=side,
                                                x=(dx+1)*game.size//2,y=(dy+1)*game.size//2))
                    self.assertEqual((ship.vx,ship.vy,ship.hp),(0,0,ship.max_hp))

    def test_closing_speed_sets_each_hulls_percentage_and_caps_at_twenty_percent(self):
        fractions = {}
        for name, speeds, lateral in (
                ("head-on", (600, -400), 0), ("stationary", (600, 0), 0),
                ("overtake", (600, 400), 0), ("glance", (600, 0), 921),
                ("cap", (1700, -1700), 0)):
            with self.subTest(name=name):
                game = FleetGame("ffa", ["dd", "cve"], rules_version=6)
                a, b = place_pair(game, speeds=speeds, lateral=lateral)
                hits = advance(game)
                self.assertCountEqual([(e["owner"], e["target"]) for e in hits], [(0, 1), (1, 0)])
                self.assertEqual((a.vx, b.vx), (0, 0))
                speed = hits[0]["closing_speed"]
                self.assertEqual(speed, hits[1]["closing_speed"])
                fraction = min(.20, speed / 10_000)
                fractions[name] = fraction
                for hit in hits:
                    ship = game.ships[hit["target"]]
                    self.assertAlmostEqual(ship.max_hp - ship.hp, fraction * ship.max_hp, places=4)
                    self.assertAlmostEqual(hit["damage"], ship.max_hp - ship.hp, places=5)
        self.assertAlmostEqual(fractions["head-on"], .10, delta=.002)
        self.assertAlmostEqual(fractions["stationary"], .06, delta=.002)
        self.assertAlmostEqual(fractions["overtake"], .02, delta=.002)
        self.assertGreater(fractions["glance"], 0)
        self.assertLess(fractions["glance"], fractions["overtake"])
        self.assertEqual(fractions["cap"], .20)

    def test_friendly_impact_costs_both_ships_hp_but_awards_no_kill(self):
        game = FleetGame("team", ["dd"] * 10, rules_version=6)
        a, b = place_pair(game)
        b.hp = 1
        self.assertEqual(len(advance(game)), 2)
        self.assertLess(a.hp, a.max_hp)
        self.assertEqual(b.hp, 0)
        self.assertEqual(game.kills, [0] * 10)
        sink, = [e for e in game.events if e["type"] == "sink"]
        self.assertEqual((sink["target"], sink["owner"], sink["cause"]), (1, -1, "collision"))

    def test_mutual_ffa_sinking_awards_both_kills_and_scuttles_carrier_aircraft(self):
        game = FleetGame("ffa", ["dd", "cve"], rules_version=6)
        a, b = place_pair(game, speeds=(400, -400))
        a.hp = b.hp = 1
        wing = game.aviation.groups[1][0]
        wing.state, wing.x, wing.y = "hold", b.x, b.y
        advance(game)
        self.assertEqual(game.result["kills"], [1, 1])
        self.assertEqual(game.result["survival_points"], [.5, .5])
        self.assertEqual(game.result["scores"], [2.5, 2.5])
        self.assertTrue(all(g.count == 0 for g in game.aviation.groups[1]))
        self.assertTrue(any(e["type"] == "plane_down" and e["reason"] == "carrier_sunk" for e in game.events))

    def test_collision_and_bomb_share_one_lethal_damage_batch(self):
        for mode, hull, hp, killer, cause in (
                ("ffa", "dd", 12, 2, "weapon"), ("ffa", "bb", 18, 0, "collision"),
                ("team", "bb", 18, -1, "collision")):
            with self.subTest(mode=mode, hull=hull):
                bomber = 2 if mode == "ffa" else 5
                lineup = ["dd"] * (3 if mode == "ffa" else 10)
                lineup[1], lineup[bomber] = hull, "cve"
                game = FleetGame(mode, lineup, rules_version=6)
                a, target = place_pair(game, speeds=(0, 0))
                target.hp = hp
                game.arsenal.airdrop(game.tick, bomber, 1, "bomber", target.x, target.y,
                                     target.x, target.y, 0)
                for _ in range(4):
                    advance(game)
                self.assertEqual(target.hp, hp)
                a.vx = 600
                impacts = advance(game)
                penalty, = [e["damage"] for e in impacts if e["target"] == 1]
                bomb, = [e["damage"] for e in game.events if e["type"] == "hit"]
                self.assertLess(max(penalty, bomb), hp)
                self.assertGreater(penalty + bomb, hp)
                sink, = [e for e in game.events if e["type"] == "sink"]
                self.assertEqual((sink["target"], sink["owner"], sink["cause"]), (1, killer, cause))
                self.assertEqual(sum(game.kills), int(killer >= 0))

    def test_contact_is_charged_once_until_ships_separate_then_hit_again(self):
        game = FleetGame("ffa", ["dd", "dd"], rules_version=6)
        a, b = place_pair(game)
        self.assertEqual(len(advance(game)), 2)
        hp = (a.hp, b.hp)
        for _ in range(5 * HZ):
            game.step([{"throttle": 100}, {}])
            self.assertFalse(any(e["type"] == "collision" for e in game.events))
        self.assertEqual((a.hp, b.hp), hp)

        a.vx = -600
        for _ in range(HZ):
            self.assertFalse(advance(game))
        self.assertGreater(b.x - a.x - a.radius - b.radius, 300)
        a.vx = 800
        for _ in range(2 * HZ):
            if advance(game):
                break
        self.assertLess(a.hp, hp[0])
        self.assertLess(b.hp, hp[1])

    def test_rollback_chain_charges_each_contact_once(self):
        game = FleetGame("ffa", ["dd"] * 3, rules_version=6)
        a, b = place_pair(game, speeds=(500, 700))
        c = game.ships[2]
        c.x, c.y = b.x + b.radius + c.radius + 2, b.y
        events = advance(game)
        self.assertCountEqual([(e["owner"], e["target"]) for e in events],
                              [(0, 1), (1, 0), (1, 2), (2, 1)])
        for ship in game.ships:
            losses = sum(e["damage"] for e in events if e["target"] == ship.seat)
            self.assertAlmostEqual(ship.hp, ship.max_hp - losses, places=5)
            self.assertEqual(ship.vx, 0)

    def test_exact_touch_allows_parallel_motion_and_separation(self):
        for speeds in ((400, 400), (-400, 400)):
            with self.subTest(speeds=speeds):
                game = FleetGame("ffa", ["dd", "dd"], rules_version=6)
                a, b = place_pair(game, speeds=speeds)
                b.x = a.x + a.radius + b.radius
                previous = (a.x, b.x)
                self.assertFalse(advance(game))
                self.assertNotEqual(a.x, previous[0])
                self.assertGreater(b.x, previous[1])
                self.assertEqual((a.hp, b.hp), (a.max_hp, b.max_hp))

    def test_terrain_stops_and_legacy_ship_collisions_remain_harmless(self):
        for version in (4, 5):
            with self.subTest(version=version):
                game = FleetGame("ffa", ["dd", "dd"], rules_version=version)
                a, b = place_pair(game)
                self.assertFalse(advance(game))
                self.assertEqual((a.vx, b.vx), (0, 0))
                self.assertEqual([s.hp for s in (a, b)], [s.max_hp for s in (a, b)])

        for obstacle in ("edge", "island"):
            with self.subTest(obstacle=obstacle):
                game = FleetGame("team", ["dd"] * 10, rules_version=6)
                ship = game.ships[0]
                ship.x, ship.y, ship.heading, ship.vx = 30_000, 30_000, 0, 600
                if obstacle == "edge":
                    ship.x = game.size - ship.radius - 2
                else:
                    game.islands = (Island(ship.x + 1000 + ship.radius + 2, ship.y, 1000),)
                x = ship.x
                self.assertFalse(advance(game))
                self.assertEqual((ship.x, ship.vx, ship.hp), (x, 0, ship.max_hp))
