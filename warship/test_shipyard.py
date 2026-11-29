"""Exercise the public blueprint file, quote API, and the C++ version 5 handshake."""
import json
from http.server import ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if __package__:
    from .build import compile_cpp
    from .design import catalog, quote
    from .fleet import FleetGame
    from .match import read_blueprints
    from .protocol import fleet_intro, fleet_observation
    from .shipyard import YardHandler
    from .simulation import HULLS
else:
    from build import compile_cpp
    from design import catalog, quote
    from fleet import FleetGame
    from match import read_blueprints
    from protocol import fleet_intro, fleet_observation
    from shipyard import YardHandler
    from simulation import HULLS


class ShipyardTests(unittest.TestCase):
    def test_cpp_gun_estimates_match_the_v6_referee(self):
        from types import SimpleNamespace
        if __package__:
            from .weapons import V6_GUNS, _damage
        else:
            from weapons import V6_GUNS, _damage
        program = r'''
#include "warship.hpp"
int main() {
    warship::Mount mount{};
    double armor, distance;
    int ap;
    while (std::cin >> mount.kind >> mount.range >> ap >> armor >> distance)
        std::cout << warship::gun_damage_v6(mount, ap, armor, distance) << '\n';
}
'''
        cases, expected = [], []
        for gun in V6_GUNS.values():
            for distance in (0, .3 * gun.range - 1, .3 * gun.range, gun.range):
                for armor in (1, 1.5, 4):
                    for ap in (0, 1):
                        cases.append(f"{gun.kind} {gun.range} {ap} {armor} {distance}")
                        expected.append(_damage(gun, "AP" if ap else "HE", distance, SimpleNamespace(armor=armor)))
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "damage.cpp")
            source.write_text(program, encoding="utf-8")
            completed = subprocess.run([compile_cpp(source)], input="\n".join(cases), capture_output=True,
                                       text=True, check=True, timeout=10)
        self.assertEqual(list(map(float, completed.stdout.split())), expected)

    def test_exported_blueprint_in_relative_team_manifest_and_exact_budget(self):
        cli = Path(__file__).with_name("shipyard.py")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ship, cost = root/"ship.json", root/"cost.json"
            subprocess.run([sys.executable, cli, "preset", "ca", "-o", ship], check=True)
            subprocess.run([sys.executable, cli, "quote", ship, "-o", cost], check=True)
            price = json.loads(cost.read_bytes())["price"]
            roster = root/"roster.json"
            roster.write_text(json.dumps({"ships": ["ship.json"]*10, "budget": price*5}), encoding="utf-8")
            designs, budget = read_blueprints(roster)
            game = FleetGame("team", ["ca"]*10, designs=designs, budget=budget)
            self.assertEqual(game.metadata()["spend"], [5*price]*2)
            with self.assertRaisesRegex(ValueError, "exceeds budget"):
                FleetGame("team", ["ca"]*10, designs=designs, budget=budget-1)
            large_budget = 2**63-1
            meta = FleetGame("team", ["ca"]*10, designs=designs, budget=large_budget).metadata()
            self.assertEqual(meta["budget_decimal"], str(large_budget))

    def test_http_quote_matches_referee_and_rejects_excess_precision(self):
        class QuietHandler(YardHandler):
            def log_message(self, *args):
                pass
        with ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/api"
                for version, suffix in ((5, "?rules=5"), (6, "")):
                    with urlopen(base+"/catalog"+suffix, timeout=5) as response:
                        self.assertEqual(json.load(response), catalog(version=version))
                    with urlopen(Request(base+"/quote"+suffix, data=b'{"hull":"dd","armor":0.1}'), timeout=5) as response:
                        self.assertEqual(json.load(response), quote({"hull": "dd", "armor": 0.1}, version=version).to_dict())
                for invalid in (b'{"hull":"ca","armor":0.10000000000000001}',
                                b'{"hull":"ca","armor":NaN}'):
                    with self.assertRaises(HTTPError) as error:
                        urlopen(Request(base+"/quote", data=invalid), timeout=5)
                    self.assertEqual(error.exception.code, 400)
                    self.assertIn("error", json.load(error.exception))
                    error.exception.close()
            finally:
                server.shutdown()
                thread.join()

    def test_cpp_player_reads_actual_fittings_unicode_name_and_capture_rule(self):
        blue = dict(hull="ca", name="白潮 护航", modules=["medium2", "hangar_fighter", "torpedo3"],
                    armor=2.5, compartments=22.5, integration=1, radar=3, control=3, power=9)
        game = FleetGame("team", list(HULLS)*2, designs=[None, blue]+[None]*8,
                         budget=60000)
        packet = fleet_intro(game.metadata(), 1, HULLS) + fleet_observation(game.observe(1))
        cpp = r'''
#include "warship.hpp"
#include <cstdlib>
struct Inspect {
    void init(const warship::GameInfo& g) {
        const auto& d = g.designs.at(g.seat);
        if (g.seat != 1 || g.domination_points != 3 || g.budget != 60000 ||
            g.spend.size() != 2 || g.spend[0] <= d.price ||
            d.name != u8"\u767d\u6f6e \u62a4\u822a" || d.mass <= d.weapon_mass ||
            d.modules != std::vector<std::string>{"medium2","hangar_fighter","torpedo3"} ||
            d.hangars != 1 || d.gun_range <= 0 || d.torpedo_range <= 0 ||
            d.power != 9 || d.integration != 1 || d.control != 3 || d.radar != 3 ||
            d.compartments != 22.5 || d.armor != 2.5) std::exit(2);
    }
    warship::Action decide(const warship::Obs& o) {
        if (o.self.armor != 2.5 || o.mounts.size() != 2 || o.mounts[1].barrels != 3 ||
            o.hangar.size() != 1 || o.hangar[0].kind != "fighter") std::exit(3);
        return {};
    }
};
WARSHIP_MAIN(Inspect)
'''
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "inspect.cpp")
            source.write_text(cpp, encoding="utf-8")
            proc = subprocess.run([str(compile_cpp(source))], input=packet, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(proc.stdout.splitlines()), 1)

    def test_cpp_v6_reads_soft_limit_and_experiment_hit_radius(self):
        blue = {"hull": "cl", "modules": ["heavy3"]*5}
        game = FleetGame("ffa", ["cl","bc"], designs=[blue,None], rules_version=6, hit_scale=1.15)
        q = game.quotes[0]
        packet = fleet_intro(game.metadata(),0,HULLS) + fleet_observation(game.observe(0))
        cpp = f'''
#include "warship.hpp"
#include <cstdlib>
struct Verify {{
    void init(const warship::GameInfo& g) {{
        const auto& d = g.designs.at(0);
        if (&warship::info() != &g || g.rules_version != 6 || g.hit_scale != 1.15 || g.kinds.at(1) != "bc" ||
            d.weapon_share <= .4 || std::abs(d.structure_factor-{q.structure_factor}) > 1e-6 ||
            std::abs(d.fire_rate_factor-{q.fire_rate_factor}) > 1e-6) std::exit(2);
    }}
    warship::Action decide(const warship::Obs& o) {{
        if (o.self.max_hp != {q.hull.hp} || o.mounts.at(0).reload != {q.mounts[0][0].reload}) std::exit(3);
        return {{}};
    }}
}};
WARSHIP_MAIN(Verify)
'''
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "v6.cpp")
            source.write_text(cpp, encoding="utf-8")
            proc = subprocess.run([str(compile_cpp(source))], input=packet, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(proc.stdout.splitlines()), 1)
