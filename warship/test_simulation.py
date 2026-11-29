"""Regression checks for command timing, information boundaries, movement and adjudication."""

from math import hypot
import unittest

if __package__:
    from .simulation import CENTER, DT, HULLS, HZ, MAPS, MAX_INSET, MAX_TICKS, SIZE, Game
else:
    from simulation import CENTER, DT, HULLS, HZ, MAPS, MAX_INSET, MAX_TICKS, SIZE, Game


class SimulationTests(unittest.TestCase):
    def test_delayed_command_preserves_entire_salvo_and_helm_order(self):
        for kind, mount in (("dd", 3), ("ca", 0), ("bb", 0)):
            with self.subTest(kind=kind):
                game = Game(kinds=(kind, "dd"))
                me = game.ships[0]
                order = dict(throttle=100, rudder=-45, weapon=mount, ammo="AP",
                             target_x=me.x + 3000, target_y=me.y)
                game.step([order, {}])
                for _ in range(me.hull.delay - 1):
                    game.step([{}, {}])
                self.assertEqual((game.tick, me.throttle, me.rudder), (me.hull.delay, 0, 0))
                self.assertEqual(game.observe(1)["projectiles"], [])
                game.step([{}, {}])
                self.assertEqual((me.throttle, me.rudder),
                                 (me.hull.throttle_rate * DT, -me.hull.rudder_rate * DT))
                fire, = [e for e in game.events if e["type"] == "fire"]
                self.assertEqual((fire["weapon"], fire["ammo"]), (mount, "AP"))
                # The enemy has no visual contact yet, but ordnance is always live and public.
                self.assertFalse(game.observe(1)["visible"])
                self.assertEqual(game.observe(0)["projectiles"], game.observe(1)["projectiles"])
                projectiles = game.observe(1)["projectiles"]
                self.assertGreater(len(projectiles), 0)
                self.assertTrue(all(p["vx"] > 0 for p in projectiles))
                game.step([{}, {}])
                self.assertEqual((me.throttle, me.rudder), (0, 0))

    def test_asymmetric_detection_depends_on_both_ship_classes(self):
        game = Game(kinds=("dd", "bb"))
        self.assertEqual(game.metadata()["detection"], [30_000, 31_500])
        game.ships[0].x, game.ships[1].x = 15_000, 46_000
        game.update_contacts()
        self.assertEqual(game.visible, [False, True])
        self.assertIsNone(game.observe(0)["enemy"])
        self.assertEqual(game.observe(1)["enemy"]["kind"], "dd")

    def test_ghost_freezes_behind_island_and_refreshes_on_reacquisition(self):
        game = Game()
        a, b = game.ships
        a.x, b.x = 30_000, 45_000
        game.step([{}, {}])
        contact = game.observe(0)["enemy"]
        self.assertIsNotNone(contact)
        # Both endpoints are still in search range. Their sight line now crosses a reef.
        b.x, b.y = 44_000, 29_000
        b.hp -= 4
        game.step([{}, {}])
        obs = game.observe(0)
        self.assertEqual((obs["visible"], obs["last_seen"], obs["enemy"]), (False, 1, contact))
        self.assertEqual(game.frame()["ghosts"][0], contact)
        obs["enemy"]["hp"] = 0
        game.step([{}, {}])
        self.assertEqual(game.observe(0)["enemy"], contact)
        b.x, b.y = 40_000, 50_000
        game.step([{}, {}])
        obs = game.observe(0)
        self.assertEqual((obs["visible"], obs["last_seen"], obs["enemy"]["hp"]), (True, 4, b.hp))
        self.assertIsNone(game.frame()["ghosts"][0])

    def test_map_spawns_and_collisions(self):
        for name in MAPS:
            game = Game(name)
            for spawn in game.map.spawns:
                for island in game.map.islands:
                    self.assertGreater(hypot(island.x - spawn.x, island.y - spawn.y),
                                       island.radius + HULLS["bb"].radius)
        game = Game()
        a, b = game.ships
        reef = game.map.islands[0]
        a.x, a.y = reef.x - reef.radius - a.radius - 2, reef.y
        a.vx = 200
        game.step([{}, {}])
        self.assertEqual((a.x, a.y, a.vx), (a.prev_x, a.prev_y, 0))
        a.x, a.y = 40_000, 50_000
        b.x, b.y = a.x + a.radius + b.radius + 10, a.y
        a.vx, b.vx = 200, -200
        game.step([{}, {}])
        for ship in game.ships:
            self.assertEqual((ship.x, ship.vx), (ship.prev_x, 0))

    def test_three_minute_zone_and_reproducible_tie_break(self):
        game = Game(seed=7)
        game.ships[0].x, game.ships[1].x = CENTER - 1500, CENTER + 1500
        self.assertEqual(game.zone, 0)
        for _ in range(90 * HZ):
            game.step([{}, {}])
        self.assertEqual(game.zone, MAX_INSET // 2)
        self.assertIsNone(game.result)
        while game.tick < 180 * HZ - 1:
            game.step([{}, {}])
        self.assertIsNone(game.result)
        game.step([{}, {}])
        self.assertEqual(SIZE - 2 * game.zone, 6000)
        self.assertEqual(game.metadata()["seed"], 7)
        self.assertEqual(game.result, dict(tick=3600, reason="time_draw_lots",
                                           winner=Game(seed=7).lot_winner))

    def test_deadline_compares_health_fraction_then_distance(self):
        for hp, expected, winner in [((12, 25), "time_hp", 0), ((20, 50), "time_center", 1)]:
            with self.subTest(hp=hp):
                game = Game(kinds=("dd", "ca"))
                game.tick = MAX_TICKS - 1
                a, b = game.ships
                a.x, b.x = CENTER - 2000, CENTER + 1000
                a.hp, b.hp = hp
                game.step([{}, {}])
                self.assertEqual((game.result["reason"], game.result["winner"]), (expected, winner))

    def test_storm_sinks_both_before_winner_is_chosen(self):
        for seed, lot_winner in ((0, 1), (1, 0)):
            game = Game(seed=seed)
            game.tick = MAX_TICKS - 2
            for s in game.ships:
                s.hp = 0.01
            game.step([{}, {}])
            self.assertEqual([s.hp for s in game.ships], [0, 0])
            self.assertEqual(game.result["reason"], "mutual_sink_draw_lots")
            self.assertEqual(game.result["winner"], lot_winner)
        game = Game()
        game.tick = MAX_TICKS - 2
        game.ships[1].x -= 1000
        for s in game.ships:
            s.hp = 0.01
        game.step([{}, {}])
        self.assertEqual(game.result["reason"], "mutual_sink_center")
        self.assertEqual(game.result["winner"], 1)


if __name__ == "__main__":
    unittest.main()
