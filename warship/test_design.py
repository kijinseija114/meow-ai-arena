"""Shipyard legality, price curves, V4 calibration and build-sheet regressions."""
from decimal import Decimal
import json
import unittest

if __package__:
    from .design import catalog, preset_design, quote
    from .simulation import HULLS
    from .weapons import LOADOUTS
else:
    from design import catalog, preset_design, quote
    from simulation import HULLS
    from weapons import LOADOUTS


class DesignTests(unittest.TestCase):
    def test_stock_five_match_v4_stats_and_weapons(self):
        for kind, hull in HULLS.items():
            with self.subTest(kind=kind):
                q = quote(preset_design(kind))
                self.assertEqual(q.hull, hull)
                self.assertLessEqual(q.weapon_share, 0.4)
                self.assertEqual(q.price, sum(q.prices.values()))
                self.assertAlmostEqual(q.mass, sum(q.weights.values()), places=5)
                if kind != "bb":
                    self.assertEqual(list(q.mounts), LOADOUTS[kind])
                else:
                    self.assertEqual([(w.kind, b) for w, b in q.mounts],
                                     [("heavy", 3)]*3 + [("small", 2), ("small", 1)])
                expected = ("fighter", "bomber", "torpedo") * {"cv": 2, "cve": 1}.get(kind, 0)
                self.assertEqual(q.hangar_roles, expected)
                self.assertEqual(json.loads(json.dumps(q.to_dict())), q.to_dict())

    def test_amounts_use_exact_tenths_and_all_inputs_are_bounded(self):
        cases = (("armor", Decimal("0.100000000000000001")), ("armor", -0.1), ("armor", 10.1),
                 ("armor", "2.0"), ("armor", float("inf")), ("compartments", Decimal("199.99")),
                 ("compartments", 200.1), ("compartments", float("nan")), ("control", -1),
                 ("control", 0.5), ("radar", True), ("power", 21), ("integration", 6))
        for key, value in cases:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                quote(dict(preset_design("dd"), **{key: value}))
        for comp, armor in ((0, 0), (200, 10), (Decimal("199.90"), Decimal("2.10"))):
            q = quote(dict(preset_design("ca"), compartments=comp, armor=armor))
            self.assertEqual(q.hull.armor, float(armor))
            self.assertEqual(q.design["compartments"], float(comp))
        for bad in ({"hull": "scout"}, {"hull": "dd", "power_level": 4},
                    {"hull": "dd", "modules": "light1"}, {"hull": "dd", "modules": ["heavy4"]}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                quote(bad)

    def test_weapon_limit_allows_exactly_40_percent_and_counts_hangars(self):
        # Bare frame 47 + power plant 85 = 132; payload 88 gives 88 / 220 exactly.
        raw = dict(hull="dd", modules=["heavy3", "heavy3", "medium3"], power=10,
                   integration=0, radar=0, control=0, compartments=0, armor=0)
        q = quote(raw)
        self.assertEqual((q.mass, q.weapon_mass, q.weapon_share), (220, 88, 0.4))
        with self.assertRaisesRegex(ValueError, "40%"):
            quote(dict(raw, modules=raw["modules"] + ["light1"]))
        with self.assertRaisesRegex(ValueError, "40%"):
            quote(dict(raw, modules=["hangar_bomber"]*4))
        self.assertEqual(quote(dict(raw, modules=[])).weapon_share, 0)

    def test_layered_weight_and_price_depend_on_equipment(self):
        bare = dict(hull="ca", modules=["medium2", "hangar_fighter"], compartments=0, armor=0)
        dry = quote(bare)
        divided = quote(dict(bare, compartments=100))
        armored = quote(dict(bare, compartments=100, armor=4))
        self.assertAlmostEqual(divided.weights["compartments"], dry.mass*0.25, places=5)
        self.assertAlmostEqual(armored.weights["armor"], divided.mass*0.2, places=5)
        self.assertEqual(divided.hull.hp-dry.hull.hp, 100)
        heavier = quote(dict(bare, modules=["medium2", "heavy2", "hangar_fighter"]))
        for attr in ("mass", "signature"):
            self.assertGreater(getattr(heavier.hull, attr), getattr(dry.hull, attr))
        self.assertLess(heavier.hull.cruise, dry.hull.cruise)
        self.assertLess(heavier.hull.drive/heavier.hull.mass, dry.hull.drive/dry.hull.mass)
        self.assertGreater(heavier.prices["control"], dry.prices["control"])

    def test_engine_radar_and_control_tradeoffs(self):
        raw = dict(hull="bb", modules=["light1"])
        a, b, c = [quote(dict(raw, power=p)) for p in (9, 10, 11)]
        self.assertGreater(c.weights["power"]-b.weights["power"], b.weights["power"]-a.weights["power"])
        advanced = quote(dict(raw, power=10, integration=4))
        self.assertLess(advanced.weights["power"], b.weights["power"])
        self.assertGreater(advanced.prices["power"], b.prices["power"])
        self.assertGreater(c.hull.cruise, a.hull.cruise)
        long_sight = quote(dict(raw, power=10, radar=6))
        self.assertEqual(long_sight.hull.search-b.hull.search, 2500)
        self.assertGreater(long_sight.price, b.price)
        low, mid, high = [quote(dict(raw, control=v)) for v in (0, 5, 10)]
        self.assertGreater(low.hull.delay, high.hull.delay)
        self.assertGreater(high.hull.rudder_rate, mid.hull.rudder_rate)
        self.assertGreater(mid.hull.throttle_rate-low.hull.throttle_rate,
                           high.hull.throttle_rate-mid.hull.throttle_rate)

    def test_mixed_mount_order_and_independent_serializable_blueprints(self):
        raw = dict(hull="ca", modules=["light2", "hangar_torpedo", "medium2", "hangar_bomber"])
        q = quote(raw)
        self.assertEqual([(w.kind, n) for w, n in q.mounts], [("small", 2), ("medium", 2)])
        self.assertEqual(q.hangar_roles, ("torpedo", "bomber"))
        raw["modules"].clear()
        q.design["modules"].clear()
        q.to_dict()["prices"].clear()
        self.assertEqual(q.price, quote(q.design).price)
        self.assertEqual(len(q.design["modules"]), 4)
        shop = catalog()
        self.assertEqual(set(shop["presets"]), set(HULLS))
        shop["presets"]["bb"]["modules"].clear()
        self.assertEqual(len(preset_design("bb")["modules"]), 5)
        json.dumps(shop, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
