"""Exercise failures through the same C++ compiler and pipe runner as real games."""
import json
from pathlib import Path
import tempfile
import unittest

if __package__:
    from .build import compiler
    from .match import duel
else:
    from build import compiler
    from match import duel


class PlayerProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            compiler()
        except ValueError as exc:
            raise unittest.SkipTest(str(exc))

    def test_two_early_exits_still_publish_a_complete_replay(self):
        # Closing stdin after both children have already exited must not undo the result.
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp, "early exit.cpp")
            source.write_text("int main() { return 0; }", encoding="utf-8")
            path = Path(temp, "duel.json")
            _, result = duel((source, source), ("dd", "bb"), "narrows", path, seed=1)
            self.assertEqual(set(result["faults"]), {0, 1})
            self.assertEqual(result["winner"], -1)
            replay = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(replay["frames"][-1]["tick"], replay["result"]["tick"])
            self.assertEqual(replay["result"]["reason"], "forfeit")

    def test_timed_out_order_cannot_advance_the_next_tick(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp, "slow player.cpp")
            source.write_text('''
#include "warship.hpp"
#include <chrono>
#include <thread>
struct Bot {
    warship::Action decide(const warship::Obs& o) {
        if (o.tick == 2) std::this_thread::sleep_for(std::chrono::seconds(4));
        return {};
    }
};
WARSHIP_MAIN(Bot)
''', encoding="utf-8")
            _, result = duel(("template", source), ("ca", "bb"), "strait", step_ms=200, seed=1)
            self.assertEqual(result["tick"], 2)
            self.assertEqual(result["winner"], 0)
            self.assertEqual(result["faults"], {1: "response timed out"})


if __name__ == "__main__":
    unittest.main()
