"""克隆档位的换边、完整性和晋级边界。"""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from clone_challenge import SOLO_OPPONENTS, main, run_stages, score_stage, stage_schedule


class CloneChallengeTests(unittest.TestCase):
    def test_personal_roster_runs_each_astra_in_its_own_directory(self):
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()), \
                patch("clone_challenge.HERE", Path(tmp)), \
                patch("sys.argv", ["clone_challenge", "--solo-opponents", "--astra-version", "both"]), \
                patch("clone_challenge.build.find_cxx"), patch("clone_challenge.compile_program"), \
                patch("clone_challenge.map_capacity", return_value=39), patch("clone_challenge.run_stages") as run:
            main()
        self.assertEqual([c.args[0]["solo"] for c in run.call_args_list], ["astra-solo", "astra"])
        self.assertEqual([c.args[1].name for c in run.call_args_list], ["solo", "team"])
        for call in run.call_args_list:
            self.assertEqual(list(call.args[0]["opponents"]), [name + "-solo" for name in SOLO_OPPONENTS])
            self.assertEqual(len(call.args[0]["opponents"]), 8)
            self.assertNotIn("kimi-solo", call.args[0]["opponents"])

    def test_schedule_uses_one_astra_and_mirrors_each_seed(self):
        for clones in (1, 2, 5, 9, 10, 31, 39):
            jobs = stage_schedule(clones)
            self.assertEqual(len(jobs), 64)
            for gid, job in enumerate(jobs):
                _, number, seed, roster, *options = job.split(" MAP=")[0].split()
                self.assertEqual((int(number), int(seed)), (gid, 1 + gid // 2))
                ids = ["1"] * clones
                ids.insert(0 if gid % 2 == 0 else clones, "0")
                self.assertEqual(roster.split(","), ids)
                self.assertIn(f"SOLO_SIDE={gid % 2}", options)
                self.assertIn(f"CLONES={clones}", options)

    def test_strict_majority_and_incomplete_batches(self):
        games = []
        for gid in range(64):
            side = gid % 2
            astra = dict(team=side, name="astra", faults_total=0, status="ok")
            clone = dict(team=1 - side, name="fable", faults_total=0, status="ok")
            roster = [clone, clone]
            roster.insert(0 if side == 0 else 2, astra)
            games.append(dict(id=gid, seed=1 + gid // 2, map="caldera", mode=3, n=3,
                              winner=side if gid < 32 else -1, formation_errors=["", ""],
                              players=[dict(player, seat=i) for i, player in enumerate(roster)]))
        tied = score_stage(games, "fable", 2)
        self.assertEqual((tied["wins"], tied["draws"], tied["passed"]), (32, 32, False))
        games[33]["winner"] = 1
        self.assertTrue(score_stage(games[::-1], "fable", 2)["passed"])
        for broken in (games[:-1], games[:-1] + [games[0]]):
            with self.assertRaises(ValueError):
                score_stage(broken, "fable", 2)

    def test_ladder_expands_past_nine_and_restarts_for_next_opponent(self):
        calls = []

        def play(arena, astra, clone, opponent, n, workers, out, replays):
            calls.append((opponent, n, arena, astra, clone))
            wins = 33 if opponent == "grok" and n <= 10 else 32
            return dict(clones=n, wins=wins, draws=0, losses=64 - wins, faults=0,
                        win_rate=wins / 64, passed=wins >= 33)

        report = dict(max_clones=31, opponents={"grok": [], "fable": []})
        with TemporaryDirectory() as tmp, redirect_stdout(StringIO()), \
                patch("clone_challenge.compile_program", side_effect=lambda name, cc, seats: seats), \
                patch("clone_challenge.play_stage", side_effect=play):
            run_stages(report, Path(tmp), "g++", 1, False)
        self.assertEqual([(p, n) for p, n, *_ in calls],
                         [("grok", n) for n in range(1, 12)] + [("fable", 1)])
        for _, n, *capacities in calls:
            self.assertEqual(capacities, [10 if n < 10 else 32] * 3)


if __name__ == "__main__":
    unittest.main()
