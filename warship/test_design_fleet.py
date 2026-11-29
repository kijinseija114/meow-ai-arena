"""Fifth-edition shipyard quotes exercised through the multiplayer referee."""
import math
import unittest

if __package__:
    from .design import preset_design, quote
    from .fleet import FleetGame
    from .simulation import Game, HULLS, HZ
else:
    from design import preset_design, quote
    from fleet import FleetGame
    from simulation import Game, HULLS, HZ


ESCORT = dict(name="复合护航", hull="ca", modules=["light2", "medium2", "hangar_bomber"],
              power=9, integration=2, radar=4, control=3, compartments=22.5, armor=2.1)


class DesignFleetTests(unittest.TestCase):
    def test_budget_default_scope_includes_every_seat_and_accepts_exact_limit(self):
        presets = tuple(HULLS)
        costs = [quote(preset_design(k)).price for k in presets]
        budget = sum(costs)
        team = FleetGame("team", presets*2, designs=[None]*10)
        meta = team.metadata()
        self.assertEqual((meta["rules_version"], meta["budget_scope"], meta["budget"], meta["spend"]),
                         (5, "team", budget, [budget, budget]))
        self.assertEqual(meta["designs"], [quote(preset_design(k)).to_dict() for k in presets*2])
        with self.assertRaisesRegex(ValueError, "exceeds budget"):
            FleetGame("team", presets*2, budget=budget-1)

        cheap, expensive = presets[costs.index(min(costs))], presets[costs.index(max(costs))]
        mixed = (cheap,)*5 + (expensive,)*5
        with self.assertRaisesRegex(ValueError, "team 1"):
            FleetGame("team", mixed, budget=5*max(costs)-1)
        ffa = FleetGame("ffa", (expensive, expensive), designs=[None, None]).metadata()
        self.assertEqual((ffa["budget_scope"], ffa["budget"], ffa["spend"]), ("ship", max(costs), [max(costs)]*2))
        with self.assertRaisesRegex(ValueError, "ship 1"):
            FleetGame("ffa", (cheap, expensive), budget=max(costs)-1)

    def test_old_modes_and_invalid_fleets(self):
        meta = FleetGame("ffa", ("dd","cv")).metadata()
        self.assertEqual(meta["rules_version"], 4)
        self.assertNotIn("designs", meta)
        self.assertEqual(Game().metadata()["rules_version"], 3)
        for opts in ({"designs": [None]}, {"designs": "dd"}, {"budget": True}, {"budget": 50.5},
                     {"budget": -1}, {"designs": [{}, None]}):
            with self.subTest(opts=opts), self.assertRaises(ValueError):
                FleetGame("ffa", ("dd","cv"), **opts)

    def test_budget_fits_the_sdk_signed_64_bit_field(self):
        maximum = (1 << 63) - 1
        for mode, count in (("team", 10), ("ffa", 2)):
            with self.subTest(mode=mode):
                self.assertEqual(FleetGame(mode, ["dd"]*count, budget=maximum).metadata()["budget"], maximum)
                with self.assertRaisesRegex(ValueError, str(maximum)):
                    FleetGame(mode, ["dd"]*count, budget=maximum+1)

    def test_guns_and_bomber_on_one_ship_in_both_modes(self):
        for mode, seats, enemy in (("team", 10, 5), ("ffa", 2, 1)):
            with self.subTest(mode=mode):
                designs = [None]*seats
                designs[0] = designs[enemy] = ESCORT
                game = FleetGame(mode, ("dd",)*seats, designs=designs, budget=10**7)
                q = quote(ESCORT)
                self.assertEqual(game.kinds[0], q.kind)
                self.assertEqual(game.metadata()["spend"][0], q.price + (
                    4*quote(preset_design("dd")).price if mode == "team" else 0))
                shooter, target = game.ships[0], game.ships[enemy]
                shooter.x, shooter.y = 28_000, 30_000
                target.x, target.y = 30_000, 30_000
                game.islands = ()
                action = dict(weapon=0, ammo="HE", target_x=target.x, target_y=target.y, launch=0,
                              group=0, air_order="ATTACK", air_x=target.x, air_y=target.y,
                              drop_distance=2000, drop_heading=0)
                obs = game.observe(0)
                self.assertEqual([(m["kind"], m["barrels"]) for m in obs["mounts"]], [("small",2),("medium",2)])
                self.assertEqual([g["kind"] for g in obs["hangar"]], ["bomber"])
                self.assertEqual((obs["self"]["max_hp"], obs["self"]["armor"]), (q.hull.hp, 2.1))
                events = []
                for tick in range(q.hull.delay+2*HZ):
                    commands = [{} for _ in range(seats)]
                    if tick == 0 or tick == q.hull.delay:
                        commands[0] = action if tick == 0 else dict(action, weapon=-1, launch=-1)
                    game.step(commands)
                    events.extend(game.events)
                self.assertTrue(any(e["type"] == "launch" and e["owner"] == 0 for e in events))
                hits = [e for e in events if e["type"] == "hit" and e["target"] == enemy]
                self.assertEqual([e["kind"] for e in hits], ["small","small","bomb"])
                self.assertAlmostEqual(target.max_hp-target.hp, 2*(3-2.1)+(12-2.1))
                self.assertEqual(game.frame()["hangars"][0][0]["ammo"], 0)

    def test_quoted_dynamics_sensor_boundary_and_inertia(self):
        game = FleetGame("ffa", ("dd","dd"), designs=[ESCORT, None], budget=10**7)
        q = quote(ESCORT)
        ship, target = game.ships
        self.assertEqual(ship.hull, q.hull)
        game.islands = ()
        ship.x, ship.y, ship.heading = 30_000, 60_000, 0
        distance = round(q.hull.search * target.hull.signature)
        self.assertEqual(game.metadata()["detection"][1][0], round(target.hull.search*q.hull.signature))
        target.x, target.y = ship.x+distance+1, ship.y
        game.update_contacts()
        self.assertFalse(game.observe(0)["visible"][1])
        target.x -= 1
        game.update_contacts()
        self.assertTrue(game.observe(0)["visible"][1])
        for _ in range(q.hull.delay+1):
            game.step([{"throttle": 100, "rudder": 45}, {}])
        expected_vx = q.hull.drive/q.hull.mass * q.hull.throttle_rate/(100*HZ*HZ)
        self.assertAlmostEqual(ship.vx, expected_vx)
        for _ in range(2*HZ):
            game.step([{"throttle": 100, "rudder": 45}, {}])
        self.assertGreater(ship.heading, 0)
        speed = math.hypot(ship.vx, ship.vy)
        self.assertGreater(speed, expected_vx)
        for _ in range(q.hull.delay+1):
            game.step([{}, {}])
        self.assertGreater(math.hypot(ship.vx, ship.vy), 0)

    def test_large_hulls_get_legal_default_deployment_and_check_actual_ring(self):
        heavy = dict(hull="cv", power=20, integration=0, radar=10, control=10,
                     compartments=200, armor=10, modules=["heavy3"]*107)
        kinds = ("cv",)*10
        game = FleetGame("team", kinds, designs=[heavy]*10, budget=10**7)
        a, b = game.ships[:2]
        self.assertGreater(a.radius, 2000)
        self.assertGreater(math.hypot(a.x-b.x, a.y-b.y), a.radius+b.radius)
        self.assertEqual(game.islands, FleetGame("team", kinds).islands)
        with self.assertRaisesRegex(ValueError, "map edge"):
            FleetGame("team", kinds, designs=[heavy]*10, budget=10**7,
                      placements={0: dict(x=2000, y=14000)})

    def test_module_order_maps_to_two_independent_command_indices(self):
        mixed = dict(hull="ca", modules=["hangar_torpedo","torpedo3","hangar_fighter","light2"])
        game = FleetGame("ffa", ("dd","dd"), designs=[mixed,None], budget=10**7)
        game.islands = ()
        a, b = game.ships
        a.x, a.y = 28000, 30000
        b.x, b.y = 30500, 30000
        obs = game.observe(0)
        self.assertEqual([(r["id"], r["kind"]) for r in obs["hangar"]], [(0,"torpedo"),(1,"fighter")])
        self.assertEqual([(r["id"], r["kind"], r["barrels"]) for r in obs["mounts"]],
                         [(0,"torpedo",3), (1,"small",2)])
        events = []
        for t in range(a.hull.delay + 9*HZ):
            command = dict(weapon=0, ammo="TORP", target_x=b.x, target_y=b.y, launch=1) if t == 0 else {}
            game.step([command, {}])
            events.extend(game.events)
        self.assertTrue(any(e["type"]=="launch" and (e["id"],e["kind"])==(1,"fighter") for e in events))
        self.assertEqual([e["damage"] for e in events if e["type"]=="hit"], [b.max_hp/4]*3)
