"""Rule-level multiplayer regression checks using the same referee as match.py."""
import math
import unittest

if __package__:
    from .fleet import FleetGame, HZ
else:
    from fleet import FleetGame, HZ


def step(game, ticks=1):
    for _ in range(ticks):
        game.step([{} for _ in game.ships])


def bomb(game, owner, target):
    ship = game.ships[target]
    game.arsenal.airdrop(game.tick, owner, 1, "bomber", ship.x, ship.y, ship.x, ship.y, 0)


class FleetTests(unittest.TestCase):
    def test_effective_helm_target_waits_in_the_ship_command_queue(self):
        game = FleetGame("ffa", ["bb", "dd"])
        game.step([{"throttle": 200, "rudder": -60}, {}])
        step(game, game.ships[0].hull.delay-1)
        self.assertEqual(game.observe(0)["helm_target"], [0, 0])
        step(game)
        self.assertEqual(game.observe(0)["helm_target"], [100, -45])
        self.assertLess(game.ships[0].throttle, 100)
        self.assertEqual(game.observe(1)["helm_target"], [0, 0])

    def test_team_rosters_and_deployment(self):
        fleet = ("bb", "dd", "ca", "cv", "cve")*2
        game = FleetGame("team", fleet, placements={3: {"x": 12_000, "y": 12_000, "heading": 259}})
        self.assertEqual(tuple(game.metadata()["kinds"]), fleet)
        meta = game.metadata()
        self.assertEqual((meta["capture_goal"], meta["point_award"], meta["stalemate_ticks"], meta["max_ticks"]),
                         (1000, 10, 6000, 199*6000))
        self.assertEqual((game.ships[3].x, game.ships[3].y, game.ships[3].heading), (12_000, 12_000, 259))
        self.assertTrue(all(sum(p[k] for k in ("x", "y")) == game.size for p in game.points))
        for placements in ({5: dict(x=12_000, y=10_000)}, {0: dict(x=6000, y=10_000)}, {15: None},
                           {0: dict(x=5000.5, y=7500)}, [None]*9):
            with self.subTest(placements=placements), self.assertRaises(ValueError):
                FleetGame("team", fleet, placements=placements)
        with self.assertRaises(ValueError):
            FleetGame("team", fleet[:-1])

    def test_circular_ffa_spawns_and_large_map_physics(self):
        for count in (2, 8, 16):
            game = FleetGame("ffa", ["dd"]*count)
            meta = game.metadata()
            self.assertEqual((meta["capture_goal"], meta["point_award"], meta["stalemate_ticks"], meta["max_ticks"]),
                             (0, 0, 0, 3600))
            center = 60_000
            for i, ship in enumerate(game.ships):
                a = math.tau*i/count
                self.assertLessEqual(abs(ship.x - (center + 50_000*math.cos(a))), 0.5)
                self.assertLessEqual(abs(ship.y - (center + 50_000*math.sin(a))), 0.5)
            before = game.ships[0].x
            game.ships[0].vx = 300
            step(game)
            self.assertGreater(game.ships[0].x, before)  # beyond 60 km in the large arena
            game.tick = game.max_ticks//2
            self.assertEqual(game.zone, 28_500)
        with self.assertRaises(ValueError):
            FleetGame("ffa", ["dd", "bb"], placements={0: dict(x=2000, y=2000)})

    def test_shared_vision_freezes_contact_and_projectiles_identify_team(self):
        game = FleetGame("team", ["dd"]*10)
        scout, enemy = game.ships[1], game.ships[5]
        scout.x, scout.y = 29_000, 30_000
        enemy.x, enemy.y = 44_000, 30_000
        step(game)
        for i in range(5):
            obs = game.observe(i)
            self.assertTrue(all(obs["visible"][:5]))
            self.assertTrue(obs["visible"][5])
            self.assertEqual(obs["contacts"][5]["x"], 44_000)
        scout.x, scout.y = 8000, 4000
        enemy.x += 500
        enemy.hp -= 3
        step(game)
        obs = game.observe(0)
        self.assertFalse(obs["visible"][5])
        self.assertEqual((obs["last_seen"][5], obs["contacts"][5]["hp"]), (1, 40))
        self.assertEqual(game.frame()["ghosts"][0][5]["x"], 44_000)
        self.assertIsNone(obs["contacts"][8])
        game.arsenal.airdrop(game.tick, 1, 2, "torpedo", 30_000, 30_000, 36_000, 30_000, 0)
        self.assertTrue(game.observe(0)["projectiles"][0]["friendly"])
        self.assertFalse(game.observe(5)["projectiles"][0]["friendly"])

    def test_contested_point_scores_once_per_second_independent_of_ship_count(self):
        game = FleetGame("team", ["dd"]*10)
        p = game.points[0]
        a, ally, b = game.ships[0], game.ships[1], game.ships[5]
        a.x, a.y = p["x"]-1000, p["y"]
        ally.x, ally.y = p["x"]+1000, p["y"]
        b.x, b.y = p["x"], p["y"]+2000
        step(game, HZ)
        self.assertTrue(p["contested"])
        self.assertEqual(game.team_scores, [0, 0])
        b.x, b.y = 54_000, 52_000
        step(game, HZ-1)
        self.assertEqual(game.team_scores, [0, 0])
        step(game)
        self.assertEqual((p["owner"], game.team_scores), (0, [10, 0]))
        a.x, a.y = 4000, 4000
        ally.x, ally.y = 7000, 4000
        step(game, HZ)
        self.assertEqual((p["owner"], game.team_scores), (-1, [10, 0]))
        game.tick = game.last_score_tick+game.metadata()["stalemate_ticks"]-2
        step(game)
        self.assertIsNone(game.result)
        step(game)
        self.assertEqual((game.zone, game.result["reason"], game.result["winner"]), (0, "stalemate", -1))
        self.assertTrue(all(s.hp == s.max_hp for s in game.ships))

    def test_scoring_on_stalemate_boundary_resets_wait_without_declaring_a_low_score_win(self):
        game = FleetGame("team", ["dd"]*10)
        game.team_scores = [930, 460]
        game.tick = 300*HZ-1
        game.ships[0].x, game.ships[0].y = game.points[0]["x"], game.points[0]["y"]
        step(game)
        self.assertEqual(game.team_scores, [940, 460])
        self.assertIsNone(game.result)
        game.ships[0].x, game.ships[0].y = 4000, 4000
        game.tick += 300*HZ-2
        step(game)
        self.assertIsNone(game.result)
        step(game)
        self.assertEqual((game.result["reason"], game.result["winner"]), ("stalemate", -1))

    def test_reaching_1000_and_simultaneous_threshold(self):
        for simultaneous in (False, True):
            game = FleetGame("team", ["dd"]*10, seed=9)
            game.team_scores = [990, 990]
            for seat, point in ((0, game.points[0]), (5, game.points[2])):
                if seat == 0 or simultaneous:
                    game.ships[seat].x, game.ships[seat].y = point["x"], point["y"]
            game.tick = HZ-1
            step(game)
            self.assertEqual(game.result["reason"], "capture")
            self.assertEqual(game.result["scores"], [1000, 1000 if simultaneous else 990])
            self.assertEqual(game.result["winner"], -1 if simultaneous else 0)

        game = FleetGame("team", ["dd"]*10)
        game.team_scores = [990, 990]
        for i, p in zip((0, 1, 5), game.points):
            game.ships[i].x, game.ships[i].y = p["x"], p["y"]
        game.tick = HZ-1
        step(game)
        self.assertEqual((game.result["scores"], game.result["winner"]), ([1010, 1000], 0))

    def test_control_requires_all_three_uncontested_points_on_one_tick(self):
        for team in (0, 1):
            game = FleetGame("team", ["dd"]*10, designs=[None]*10)
            self.assertEqual(game.metadata()["domination_points"], 3)
            for i, point in enumerate(game.points[:2]):
                ship = game.ships[team*5+i]
                ship.x, ship.y = point["x"], point["y"]
            step(game)
            self.assertIsNone(game.result)
            self.assertEqual(game.points[2]["owner"], -1)
            p = game.points[2]
            ally, opponent = game.ships[team*5+2], game.ships[(1-team)*5]
            ally.x, ally.y = p["x"], p["y"]
            opponent.x, opponent.y = p["x"]+p["radius"], p["y"]
            step(game)
            self.assertTrue(p["contested"])
            self.assertIsNone(game.result)
            opponent.x += 1
            step(game)
            self.assertEqual([p["owner"] for p in game.frame()["points"]], [team]*3)
            self.assertEqual((game.result["reason"], game.result["winner"], game.result["tick"],
                              game.result["scores"]), ("domination", team, 3, [0, 0]))

    def test_v4_occupying_all_points_only_adds_score(self):
        game = FleetGame("team", ["dd"]*10)
        self.assertEqual(game.metadata()["domination_points"], 0)
        for ship, point in zip(game.ships, game.points):
            ship.x, ship.y = point["x"], point["y"]
        step(game, HZ)
        self.assertIsNone(game.result)
        self.assertEqual(game.team_scores, [30,0])

    def test_domination_and_threshold_on_same_tick_obey_elimination_priority(self):
        for wipe in (False, True):
            game = FleetGame("team", ["dd"]*10, designs=[None]*10)
            game.team_scores[0] = 970
            game.tick = HZ - 5
            for ship, point in zip(game.ships, game.points):
                ship.x, ship.y = point["x"], point["y"]
            defender, p = game.ships[5], game.points[2]
            defender.x, defender.y = p["x"]+1000, p["y"]
            for seat in (range(5,10) if wipe else (5,)):
                game.ships[seat].hp = 1
                bomb(game, 0, seat)
            step(game, 4)
            self.assertIsNone(game.result)
            self.assertTrue(p["contested"])
            step(game)
            self.assertEqual([p["owner"] for p in game.points], [0,0,0])
            self.assertEqual((game.result["reason"], game.result["winner"], game.result["scores"]),
                             ("elimination" if wipe else "domination", 0, [1000,0]))

    def test_wiping_out_opponents_wins_even_when_trailing_in_points(self):
        game = FleetGame("team", ["dd"]*10)
        game.team_scores = [0, 990]
        for i in range(5, 10):
            game.ships[i].hp = 1
            bomb(game, 0, i)
        step(game, 5)
        self.assertFalse(any(s.hp > 0 for s in game.ships[5:]))
        self.assertEqual((game.result["reason"], game.result["winner"], game.result["scores"]),
                         ("elimination", 0, [0, 990]))

    def test_last_enemy_sinks_on_the_same_tick_as_a_capture_win(self):
        game = FleetGame("team", ["dd"]*10)
        game.team_scores[0] = 990
        game.ships[0].x, game.ships[0].y = game.points[0]["x"], game.points[0]["y"]
        game.tick = HZ-5
        for i in range(5, 10):
            game.ships[i].hp = 1
            bomb(game, 0, i)
        step(game, 5)
        self.assertEqual((game.result["reason"], game.result["winner"], game.result["scores"]),
                         ("elimination", 0, [1000, 0]))

    def test_simultaneous_team_wipe_without_capture_is_a_draw(self):
        game = FleetGame("team", ["dd"]*10)
        game.team_scores[1] = 20
        for i, s in enumerate(game.ships):
            s.hp = 1
            bomb(game, (i+5) % 10, i)
        step(game, 5)
        self.assertEqual((game.result["reason"], game.result["winner"]), ("all_sunk", -1))

    def test_ffa_weapon_kills_survival_points_and_same_tick_deaths(self):
        game = FleetGame("ffa", ["dd"]*8)
        game.ships[7].hp = 1
        bomb(game, 0, 7)
        step(game, 5)
        self.assertEqual((game.kills[0], game.survival_points()[7]), (1, 0))
        for target in (5, 6):
            game.ships[target].hp = 1
            bomb(game, 2, target)
        step(game, 5)
        self.assertEqual(game.survival_points()[5:7], [1.5, 1.5])
        self.assertEqual(game.kills[2], 2)
        # A same-tick kill is awarded once, to the largest damage contributor.
        game.ships[4].hp = 10
        bomb(game, 0, 4)
        bomb(game, 1, 4)
        bomb(game, 1, 4)
        step(game, 5)
        sink, = [e for e in game.events if e["type"] == "sink"]
        self.assertEqual((sink["target"], sink["owner"], game.kills[1]), (4, 1, 1))
        # The last survivor is first by survival and earns 7 in an eight-ship game.
        for target in (0, 1, 3):
            game.ships[target].hp = 1
            bomb(game, 2, target)
        step(game, 5)
        result = game.result
        self.assertEqual((result["survival_points"][2], result["winner"], result["scores"][2]), (7, 2, 17))
        self.assertEqual(sorted(result["ranks"]), list(range(1, 9)))

    def test_forfeit_is_local_and_events_survive_until_next_recorded_step(self):
        game = FleetGame("team", ["cv"]*10)
        g = game.aviation.groups[1][0]
        g.state, g.x, g.y = "hold", 27_000, 32_000
        game.forfeit([1])
        self.assertIsNone(game.result)
        self.assertFalse(game.observe(0)["alive"][1])
        step(game)
        self.assertEqual([e["type"] for e in game.events], ["sink", "plane_down"])
        step(game)
        self.assertEqual(game.events, [])
        game.forfeit([0, 2, 3, 4])
        self.assertEqual((game.result["reason"], game.result["winner"]), ("team_forfeit", 1))

    def test_free_for_all_storm_kills_all_same_tick_without_kill_credit(self):
        game = FleetGame("ffa", ["dd"]*8)
        game.tick = game.max_ticks-1
        for s in game.ships:
            s.hp = 0.001
        step(game)
        self.assertEqual(game.result["kills"], [0]*8)
        self.assertEqual(game.result["survival_points"], [3.5]*8)
        self.assertEqual(game.result["scores"], [3.5]*8)


if __name__ == "__main__":
    unittest.main()
