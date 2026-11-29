"""Exercise action formats, the match-check report, and a C++17 player against the V6 referee."""
from contextlib import redirect_stdout
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import match
    from .build import compiler
    from .protocol import read_action
else:
    import match
    from build import compiler
    from protocol import read_action


class ActionPacketTests(unittest.TestCase):
    def test_surface_and_air_field_order(self):
        surface = b"12 -100 45 2 AP 345 678"
        expected = dict(throttle=-100, rudder=45, weapon=2, ammo="AP", target_x=345, target_y=678)
        self.assertEqual(read_action(surface + b"\r\n", 12), expected)
        air = b" 3 4 PILOT 567 890 123 270 -65 18"
        self.assertEqual(read_action(surface + air + b"\n", 12),
                         dict(expected, launch=3, group=4, air_order="PILOT", air_x=567, air_y=890,
                              drop_distance=123, drop_heading=270, air_throttle=-65, air_rudder=18))

    def test_faulty_actions_are_rejected_on_the_current_tick(self):
        surface = b"7 0 0 -1 HE 10 20"
        packets = (
            b"6 0 0 -1 HE 10 20",                # stale response
            b"7 0 0 -1 HE 10",                   # missing coordinate
            b"7 0 0 -1 he 10 20",                # case-sensitive ammo
            b"7 0.5 0 -1 HE 10 20",              # non-integer control
            b"7 0 0 -1 HE 2147483648 20",        # coordinate out of protocol range
            b"7 0 0 -1 \xff 10 20",                # non-ASCII
            surface + b" -1 -1",                 # incomplete air extension
            surface + b" -1 0 FLY 0 0 0 0 0 0",  # unknown air order
            surface + b" -1 0 MOVE 0 0 0 0 0 0 debug",
        )
        for packet in packets:
            with self.subTest(packet=packet), self.assertRaisesRegex(ValueError, "invalid action at tick 7"):
                read_action(packet, 7)


class CheckReportTests(unittest.TestCase):
    def test_json_reports_played_seats_and_distinguishes_a_loss_from_a_fault(self):
        for version, modes, faults in ((6, ["team", "team", "ffa"], {}), (5, ["team", "ffa"], {}),
                                      (4, ["team", "ffa"], {1: "player exited"})):
            with self.subTest(rules=version):
                def play(mode, specs, kinds, chart, **options):
                    result = dict(mode=mode, winner=1, reason="elimination", tick=100)
                    if mode == "ffa" and faults:
                        result["faults"] = faults
                    return {"seed": options["seed"]}, result

                args = ["match.py", "check", "player.cpp", "--opponent", "weak",
                        "--seed", "9", "--rules", str(version), "--json"]
                output = io.StringIO()
                with patch.object(sys, "argv", args), redirect_stdout(output), \
                        patch.object(match, "fleet_match", side_effect=play) as referee:
                    exit_code = match.main()
                report = json.loads(output.getvalue())
                self.assertEqual((report["player"], report["opponent"], report["rules_version"]),
                                 ("player.cpp", "weak", version))
                self.assertEqual(report["ok"], not faults)
                self.assertEqual(exit_code, int(bool(faults)))
                self.assertEqual([g["mode"] for g in report["games"]], modes)
                self.assertEqual(report["games"][-1]["faults"], {str(k): v for k, v in faults.items()})
                for game, call in zip(report["games"], referee.call_args_list):
                    mode, players, hulls, chart = call.args
                    self.assertEqual(call.kwargs["rules_version"], version)
                    seats = [i for i, p in enumerate(players) if p == "player.cpp"]
                    self.assertEqual((game["player_seats"], game["kinds"], game["map"], game["seed"]),
                                     (seats, hulls, chart, 9))
                    self.assertEqual(seats, list(range(5) if mode == "team" else range(0, len(hulls), 2)))

    def test_json_check_explains_startup_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder, "missing.cpp")
            result = subprocess.run([sys.executable, match.__file__, "check", missing, "--json"],
                                    capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(report["games"], [])
        self.assertIn("Player not found", report["error"])


class AgentMatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            compiler()
        except ValueError as exc:
            raise unittest.SkipTest(str(exc))

    def test_raw_and_sdk_players_share_a_match_with_per_seat_faults(self):
        # Seat 0 sends a legal 512-byte line on each turn, then repeats tick 30.
        # Seat 1 sends 513 bytes at startup. Seat 2 uses only the SDK's decide callback.
        with tempfile.TemporaryDirectory() as folder:
            raw = Path(folder, "raw.cpp")
            raw.write_text(r'''
#include <iostream>
#include <sstream>
#include <string>
#ifdef _WIN32
#include <cstdio>
#include <fcntl.h>
#include <io.h>
#endif
int main() {
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);  // Count the same newline byte on every platform.
#endif
    std::string line, tag;
    int seat;
    if (!std::getline(std::cin, line) || !(std::istringstream(line) >> tag >> seat)
        || tag != "WARSHIP/6") return 1;
    while (std::getline(std::cin, line)) {
        int tick;
        if (!(std::istringstream(line) >> tag >> tick) || tag != "F") return 2;
        std::string action = std::to_string(tick == 31 ? 30 : tick) + " 0 0 -1 HE 0 0";
        action.resize(seat == 0 ? 511 : 512, ' ');
        std::cout << action << std::endl;
    }
}
''', encoding="utf-8")
            player = Path(folder, "player.cpp")
            player.write_text(r'''
#include "warship.hpp"
struct Bot {
    warship::Action decide(const warship::Obs& o) {
        const auto& game = warship::info();
        warship::Action a;
        if (game.mode == "ffa" && game.rules_version == 6 && game.seat == o.self.seat
            && game.kinds.at(game.seat) == o.self.kind) {
            a.throttle = 70 + game.seat;
            a.rudder = game.delay.at(game.seat);
        }
        return a;
    }
};
WARSHIP_MAIN(Bot)
''', encoding="utf-8")
            helm_history = []

            def record_helm(game):
                helm_history.append(game.observe(2)["helm_target"])

            header, result = match.fleet_match("ffa", [raw, raw, player], ["dd", "ca", "cl"], seed=7,
                                               rules_version=6, on_tick=record_helm)
        self.assertEqual(result["faults"], {0: "invalid action at tick 31", 1: "invalid or oversized output"})
        self.assertEqual((result["winner"], result["tick"]), (2, 31))
        delay = header["designs"][2]["stats"]["delay"]
        self.assertEqual(helm_history, [[0, 0]] * delay + [[72, delay]] * (31 - delay))


if __name__ == "__main__":
    unittest.main()
