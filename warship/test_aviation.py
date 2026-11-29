"""Carrier integration checks through the same ticks and observations used by bots."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from .simulation import Game, HULLS, HZ
    from .fleet import FleetGame
    from .aviation import Aviation
    from .weapons import Arsenal
else:
    from simulation import Game, HULLS, HZ
    from fleet import FleetGame
    from aviation import Aviation
    from weapons import Arsenal


def step(game, action=None):
    game.step([action or {}, {}])


def launch(game, slot):
    step(game, {"launch": slot})
    for _ in range(game.ships[0].hull.delay):
        step(game)
    return game.aviation.groups[0][slot]


def fleet(kinds, teams):
    ships = [SimpleNamespace(seat=i, kind=kind, x=2000+i*2000, y=3000, hp=50, heading=0, radius=500)
             for i, kind in enumerate(kinds)]
    return Aviation(kinds, teams, 120_000), ships


class FleetAviationTests(unittest.TestCase):
    def test_replay_plane_visibility_matches_each_bot_without_resnapshotting(self):
        game = FleetGame("ffa", ("cv", "cv", "cv"))
        for i, x in enumerate((50000, 58000, 100000)):
            group = game.aviation.groups[i][0]
            group.x, group.y, group.state = x, 50000, "hold"
            game.ships[i].x, game.ships[i].y = 5000, 5000

        observations = [game.observe(i)["aircraft"] for i in range(3)]
        self.assertEqual([[g["owner"] for g in row] for row in observations], [[0,1], [0,1], [2]])
        group_type = type(game.aviation.groups[0][0])
        with patch.object(group_type, "snapshot", autospec=True, side_effect=group_type.snapshot) as snapshot:
            frame = game.frame()
        self.assertEqual(snapshot.call_count, 3)
        self.assertEqual(frame["plane_visibility"],
                         [[dict(owner=g["owner"], id=g["id"]) for g in row] for row in observations])
        self.assertEqual([g["owner"] for g in game.aviation.visible_aircraft(0, game.ships, plane_air_range=7999)],
                         [0])

    def test_strike_groups_release_once_then_rearm_at_landing(self):
        for slot, kind in ((1,"bomber"), (2,"torpedo")):
            with self.subTest(kind=kind):
                air, ships = fleet(("cve","dd"), (0,1))
                ships[1].x = 90000
                arsenal = Arsenal(("cve","dd"), teams=(0,1), map_size=120000)
                order = {"group": slot, "air_order": "ATTACK", "air_x": ships[0].x+500,
                         "air_y": ships[0].y, "drop_distance": 500, "drop_heading": 0}
                g = air.groups[0][slot]
                for tick in range(2*HZ):
                    air.begin_tick(tick,ships,[{"launch":slot} if tick==0 else {},{}],[order,{}],arsenal)
                    air.advance(tick+1,ships)
                self.assertEqual(len(arsenal.shots), 1)
                self.assertEqual((g.ammo,g.payload,g.state), (0,0,"return"))
                for tick in range(2*HZ,10*HZ):
                    air.begin_tick(tick,ships,[{},{}],[order,{}],arsenal)
                    air.advance(tick+1,ships)
                self.assertEqual((g.ammo,g.state), (1,"ready"))
                self.assertEqual(air.hangar(0)[slot]["ammo"], 1)

    def test_shared_deck_orders_are_fifo_and_deduplicate(self):
        air, ships = fleet(("cv", "dd"), (0, 1))
        ships[1].x = 70000  # Keep the opponent's AA away from the recovering group.
        arsenal = Arsenal(("cv", "dd"), teams=(0, 1), map_size=120000)
        operations = []
        for tick in range(3*10*HZ+1):
            # Order another launch before group 0 arrives. Later repeated orders
            # must wait behind its landing, and cannot reserve extra deck slots.
            slot = 0 if tick == 0 else (1 if tick == 1 else 2)
            immediate = {"group": 0, "air_order": "RETURN"} if tick == 1 else {}
            delayed = [{"launch": slot}, {}]
            events = air.begin_tick(tick, ships, delayed, [immediate, {}], arsenal)
            if tick == 0:
                g = air.groups[0][0]
                self.assertEqual(air.aircraft()[0]["ammo"], 30)
                g.hp, g.ammo = 17, 10
            operations.extend((tick,e["type"],e["id"]) for e in events if e["type"] in ("land","launch"))
            for e in air.advance(tick+1, ships):
                if e["type"] in ("land","launch"):
                    operations.append((tick+1,e["type"],e["id"]))
            if tick == 2:
                manifest = [(e["deck_position"], e["deck_order"]) for e in air.hangar(0)]
                self.assertEqual(manifest[:4], [(1,"land"), (0,"launch"), (2,"launch"), (-1,"none")])
        self.assertEqual(operations, [(0,"launch",0), (200,"launch",1), (400,"land",0), (600,"launch",2)])
        self.assertEqual((g.hp, g.ammo, air.hangar(0)[0]["ammo"]), (17, 30, 30))

    def test_fighter_only_spends_rounds_in_combat_once_per_second(self):
        air, ships = fleet(("cve", "cv"), (0, 1))
        fighter = air.groups[0][0]
        fighter.x, fighter.y, fighter.state, fighter.hp = 70000, 60000, "hold", 5
        bombers = [air.groups[1][i] for i in (1,4)]
        for g in bombers:
            g.x, g.y, g.state = 72001, 60000, "hold"
        for tick in range(1,HZ+1):
            air.advance(tick, ships)
        self.assertEqual(fighter.ammo, 30)
        for g in bombers:
            g.x = 72000
        for pulse in range(1,31):
            effects = []
            for tick in range(pulse*HZ+1,(pulse+1)*HZ+1):
                effects.extend(e for e in air.advance(tick, ships) if e["type"] == "aa_tracer")
            self.assertEqual([(e["owner"],e["group"],e["target"],e["target_group"]) for e in effects],
                             [(0,0,1,1), (0,0,1,4)])
            self.assertEqual(fighter.ammo, 30-pulse)
        self.assertEqual(fighter.state,"return")
        fighter.command({"air_order":"MOVE", "air_x":75000, "air_y":60000})
        self.assertEqual(fighter.state,"return")
        self.assertTrue(all(g.hp > 0 for g in bombers))
        self.assertEqual(air.hangar(0)[0]["ammo"], 0)

    def test_area_damage_only_hits_enemies_and_effects_have_both_endpoints(self):
        air, ships = fleet(("cv", "dd", "ca", "cve"), (0, 0, 0, 1))
        friendly, enemy = air.groups[0][1], air.groups[3][1]
        friendly.x, friendly.y, friendly.state = 86000, 70000, "hold"
        enemy.x, enemy.y, enemy.state = 86000, 70000, "hold"
        ships[1].x, ships[1].y = 72000, 70000
        ships[2].x, ships[2].y = 76000, 70000
        effects = [e for e in air.advance(HZ, ships) if e["type"] in ("aa_tracer", "aa_flak")]
        self.assertEqual([(e["owner"], e["type"]) for e in effects], [(1,"aa_tracer"),(2,"aa_flak")])
        for e in effects:
            self.assertEqual((e["x"], e["y"], e["z"]), (ships[e["owner"]].x,70000,0))
            self.assertEqual((e["target"],e["target_group"],e["target_x"],e["target_y"],e["target_z"]),
                             (3,1,enemy.x,enemy.y,enemy.z))
            self.assertGreater(e["burst_tick"], e["tick"])
        self.assertEqual(friendly.hp, 30)
        self.assertLess(enemy.hp, 30)

    def test_shared_air_visibility_local_ship_spotting_and_scuttle(self):
        air, ships = fleet(("cv", "dd", "cve"), (0, 0, 1))
        scout, contact = air.groups[0][0], air.groups[2][1]
        scout.x, scout.y, scout.state = 60000, 50000, "hold"
        contact.x, contact.y, contact.state = 68000,50000,"hold"
        self.assertEqual([p["owner"] for p in air.visible_aircraft(1,ships)], [0,2])
        contact.x += 1
        self.assertEqual([p["owner"] for p in air.visible_aircraft(1,ships)], [0])
        ships[1].x,ships[1].y = contact.x+15000, contact.y
        self.assertEqual([p["owner"] for p in air.visible_aircraft(0,ships)], [0,2])
        ships[2].x,ships[2].y = scout.x+4000,scout.y
        self.assertTrue(air.spots(0,ships[2]))
        ships[2].x += 1
        self.assertFalse(air.spots(0,ships[2]))
        scout.command({"air_order":"MOVE","air_x":119900,"air_y":100000})
        self.assertEqual(scout.goal, (119900,100000))
        ships[0].hp = ships[1].hp = 0
        self.assertEqual(air.visible_aircraft(1,ships), [])
        losses = air.remove_sunk(ships)
        self.assertEqual([(e["owner"],e["count"],e["reason"]) for e in losses], [(0,6,"carrier_sunk")])
        self.assertTrue(all(g["state"]=="lost" for g in air.hangar(0)))
        self.assertEqual(air.remove_sunk(ships), [])
        self.assertTrue(contact.airborne)


class AviationTests(unittest.TestCase):
    def test_hulls_decks_and_shared_delayed_launch(self):
        self.assertEqual({k: h.hp for k, h in HULLS.items()},
                         {"dd": 40, "ca": 100, "bb": 170, "cve": 70, "cv": 120})
        for carrier, slots in (("cve", 3), ("cv", 6)):
            with self.subTest(carrier=carrier):
                game = Game(kinds=(carrier, "bb"))
                deck = game.observe(0)["hangar"]
                self.assertEqual([g["kind"] for g in deck], ["fighter", "bomber", "torpedo"]*(slots//3))
                self.assertTrue(all((g["count"], g["hp"], g["state"]) == (6, 30, "ready") for g in deck))
                self.assertEqual(game.observe(1)["hangar"], [])
                delay = game.ships[0].hull.delay
                for _ in range(delay):
                    step(game, {"launch": 0})
                self.assertEqual(game.observe(0)["aircraft"], [])
                step(game, {"launch": 1})
                self.assertEqual(game.observe(0)["launch_cd"], 199)
                self.assertEqual([g["id"] for g in game.observe(1)["aircraft"]], [0])
                for _ in range(199):
                    step(game, {"launch": 1})
                self.assertEqual(game.observe(0)["launch_cd"], 0)
                self.assertEqual(len(game.observe(0)["aircraft"]), 1)
                step(game, {"launch": 1})
                self.assertEqual([g["id"] for g in game.observe(0)["aircraft"]], [0, 1])

    def test_immediate_steering_persists_and_each_type_reaches_design_speed(self):
        for slot, speed in ((0, 5_000), (1, 4_000), (2, 4_000)):
            with self.subTest(slot=slot):
                game = Game(kinds=("cve", "bb"))
                g = launch(game, slot)
                start = g.x
                step(game, dict(group=slot, air_order="MOVE", air_x=40_000, air_y=g.y))
                self.assertGreater(g.x, start)
                self.assertLess(g.vx, speed)
                for _ in range(10):
                    step(game)
                self.assertEqual((g.vx, g.vy), (speed, 0))
                step(game, dict(group=slot, air_order="MOVE", air_x=g.x, air_y=g.y+3000))
                self.assertEqual((g.vx, g.vy), (0, speed))

    def test_manual_orders_take_effect_now_and_persist_with_velocity_inertia(self):
        game = Game(kinds=("cv", "dd"))
        g = launch(game, 0)
        step(game, dict(group=0, air_order="PILOT", air_throttle=100, air_rudder=0))
        self.assertEqual((g.state, g.throttle, g.rudder, g.vx), ("pilot", 100, 0, 500))
        for _ in range(10):
            step(game)
        self.assertEqual(g.vx, 5000)
        step(game, dict(group=0, air_order="PILOT", air_throttle=-120, air_rudder=50))
        snapshot = game.observe(1)["aircraft"][0]
        self.assertEqual((snapshot["throttle"], snapshot["rudder"]), (-100, 45))
        self.assertEqual(g.heading, 6)
        self.assertTrue(0 < g.vx < 5000)
        step(game, dict(group=0, air_order="PILOT", air_throttle=-100, air_rudder=0))
        for _ in range(HZ):
            step(game)
        self.assertLess(g.vx, -4900)
        step(game, dict(group=0, air_order="MOVE", air_x=g.x, air_y=g.y+1000))
        snapshot = game.frame()["aircraft"][0]
        self.assertEqual((snapshot["state"], snapshot["throttle"], snapshot["rudder"]), ("move", 0, 0))

    def test_manual_flight_stops_at_boundary_and_can_reverse(self):
        game = Game(kinds=("cv", "dd"))
        g = launch(game, 1)
        g.x, g.y, g.heading = 59_995, 1000, 0
        step(game, dict(group=1, air_order="PILOT", air_throttle=100))
        self.assertEqual((g.x, g.vx), (60_000, 0))
        step(game, dict(group=1, air_order="PILOT", air_throttle=-100))
        self.assertLess(g.x, 60_000)

    def test_ship_aa_per_second_all_hulls_and_inclusive_boundary(self):
        for hull, factor in (("cve", 0.05), ("cv", 0.1), ("dd", 0.1), ("ca", 0.3), ("bb", 0.4)):
            with self.subTest(hull=hull):
                game = Game(kinds=("cve", hull))
                g = launch(game, 0)
                enemy = game.ships[1]
                g.x, g.y = enemy.x-15_001, enemy.y
                while game.tick % HZ:
                    step(game)
                self.assertEqual(g.hp, 30)
                g.x += 1
                for _ in range(HZ-1):
                    step(game)
                self.assertEqual(g.hp, 30)
                step(game)
                self.assertAlmostEqual(30-g.hp, 5*factor/15.5**0.7, places=6)

    def test_fighter_radius_and_simultaneous_losses_have_no_seat_bias(self):
        game = Game(kinds=("cve", "cv"))
        red, blue = (deck[0] for deck in game.aviation.groups)
        red.state = blue.state = "hold"
        red.x, blue.x, red.y, blue.y = 29_000, 31_001, 30_000, 30_000
        red.hp = blue.hp = 0.1  # one damaged survivor in each group
        for _ in range(HZ):
            step(game)
        self.assertEqual((red.hp, blue.hp), (0.1, 0.1))
        blue.x -= 1
        for _ in range(HZ):
            step(game)
        self.assertEqual(game.observe(0)["aircraft"], [])
        self.assertEqual((red.state, blue.state), ("lost", "lost"))
        losses = [(e["owner"], e["count"]) for e in game.events if e["type"] == "plane_down"]
        self.assertEqual(losses, [(0, 1), (1, 1)])
        self.assertEqual(launch(game, 0).state, "lost")

    def test_each_five_hp_remove_one_plane_and_scouting_freezes_on_loss(self):
        game = Game(kinds=("cve", "bb"))
        g = launch(game, 2)
        enemy = game.ships[1]
        g.x, g.y, g.hp = enemy.x-8000, enemy.y, 25.01
        game.update_contacts()
        self.assertTrue(game.observe(0)["visible"])
        self.assertEqual(g.count, 6)
        while game.tick % HZ:
            step(game)
        self.assertEqual(g.count, 5)
        self.assertIn(("plane_down", 1), [(e["type"], e.get("count")) for e in game.events])
        seen = game.observe(0)["enemy"]
        g.x -= 1
        enemy.hp -= 1
        step(game)
        self.assertFalse(game.observe(0)["visible"])
        self.assertEqual(game.observe(0)["enemy"], seen)

    def test_dive_locks_target_takes_extra_aa_and_survivors_rearm(self):
        game = Game(kinds=("cve", "bb"))
        g = launch(game, 1)
        enemy = game.ships[1]
        enemy.x, enemy.y = g.x+2000, g.y
        # Start immediately after an AA pulse, already at the requested dive gate.
        while game.tick % HZ:
            step(game)
        g.x, g.y = enemy.x-1000, enemy.y
        before = g.hp
        step(game, dict(group=1, air_order="ATTACK", air_x=enemy.x, air_y=enemy.y,
                        drop_distance=1000, drop_heading=0))
        self.assertEqual(g.state, "dive")
        self.assertLess(g.z, 800)
        for _ in range(HZ-1):
            step(game, dict(group=1, air_order="PILOT", air_throttle=-100, air_rudder=45))
        self.assertEqual((g.x, g.y, g.z), (enemy.x, enemy.y, 100))
        self.assertAlmostEqual(before-g.hp, 1.5*5*0.4/0.5**0.7, places=6)
        release_hp, release_height = g.hp, g.z
        step(game)
        self.assertEqual((g.state, g.payload), ("return", 0))
        self.assertEqual([e["kind"] for e in game.events if e["type"] == "fire"], ["bomb"])
        bomb, = game.arsenal.shots
        self.assertEqual(bomb.state(bomb.fired)[2], release_height)
        while g.state == "return":
            step(game, dict(group=1, air_order="PILOT", air_throttle=-100, air_rudder=45))
        self.assertEqual(enemy.hp, enemy.max_hp - (12-enemy.armor))
        self.assertLessEqual(g.hp, release_hp)
        parked_hp = g.hp
        while game.observe(0)["launch_cd"]:
            step(game)
        launch(game, 1)
        self.assertEqual((g.hp, g.payload, g.state), (parked_hp, 1, "hold"))

    def test_torpedo_release_point_and_direction_and_invalid_air_orders(self):
        game = Game(kinds=("cve", "dd"))
        g = launch(game, 2)
        step(game, dict(group=2, air_order="ATTACK", air_x=0, air_y=g.y, drop_distance=1000, drop_heading=0))
        self.assertEqual(g.state, "hold")  # release point would be outside the board
        step(game, dict(group=2, air_order="ATTACK", air_x=g.x+3000, air_y=g.y+2000,
                        drop_distance=2000, drop_heading=90))
        self.assertEqual(g.state, "attack")
        self.assertEqual(game.observe(1)["projectiles"], [])
        for _ in range(2*HZ):
            step(game)
            shots = game.observe(1)["projectiles"]
            if shots:
                break
        self.assertEqual(len(shots), 1)
        self.assertEqual((shots[0]["ammo"], shots[0]["vx"], shots[0]["vy"]), ("TORP", 0, 333))
        self.assertEqual((g.payload, g.state), (0, "return"))


if __name__ == "__main__":
    unittest.main()
