"""Pure schedule/scoring tests; add --integration for real dev-only cross-referee games."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

import bench_exrl as b

INTEGRATION = "--integration" in sys.argv
if INTEGRATION:
    sys.argv.remove("--integration")


def game(gid, winner):
    side = gid % 2
    return dict(id=gid, seed=900001+gid//2, n=6, map="caldera", mode=3, steps=1, digest="0"*16,
                winner=winner, formation_errors=["", ""], players=[
                    dict(seat=k, team=side if k == side*5 else 1-side, name="astra-exrl" if k == side*5 else "astra",
                         status="ok", invalid=0, timeouts=0, faults_total=0) for k in range(6)])


class Contract(unittest.TestCase):
    def reject(self, *args):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            b.options(list(args))

    def test_seed_firewall(self):
        self.assertGreater(b.options([]).first_seed, 32)
        for v in ("0", "1", "32", "-1", "18446744073709551616"):
            self.reject("--first-seed", v)
        self.reject("--first-seed", "18446744073709551615", "--pairs", "2")
        self.assertEqual(b.options(["--first-seed", str(2**64-1), "--pairs", "1"]).first_seed, 2**64-1)
        self.reject("--workers", "9")
        self.reject("--pairs", "0")
        self.reject("--final-sha256", "0"*64)

    def test_final_is_locked(self):
        args = ["--mode", "official", "--final-sha256", "f"*64]
        a = b.options(args)
        self.assertEqual((a.backend, a.first_seed, a.pairs), ("arena", 1, 32))
        self.reject("--mode", "official")
        for bad in (("--backend", "inline"), ("--pairs", "32"), ("--first-seed", "33"), ("--replays",), ("--print-freeze",), ("submission.exe",)):
            self.reject(*args, *bad)
        self.assertEqual(b.schedule("official", 1, 32), b.challenge.stage_schedule(5))
        with self.assertRaises(ValueError):
            b.schedule("official", 33, 32)
        with self.assertRaises(ValueError):
            b.schedule("dev", 1, 1)

    def test_dev_seat_and_seed_pairing(self):
        lines = b.schedule("dev", 900001, 2)
        self.assertEqual([s.split()[1:4] for s in lines], [
            ["0", "900001", "0,1,1,1,1,1"], ["1", "900001", "1,1,1,1,1,0"],
            ["2", "900002", "0,1,1,1,1,1"], ["3", "900002", "1,1,1,1,1,0"]])
        self.assertTrue(all(f"MODE=3 CLONES=5 SOLO_SIDE={i%2} MAP={b.challenge.MAP}" in s for i,s in enumerate(lines)))

    def test_draw_is_not_win_and_results_are_per_side(self):
        games = [game(i, v) for i, v in enumerate([0, 1, -1, 0])]
        stats = b.score(list(reversed(games)), 900001, 2, "arena")
        self.assertEqual([stats[k] for k in ("wins", "draws", "losses", "left_wins", "right_wins", "left_draws", "right_losses")], [2,1,1,1,1,1,1])
        self.assertEqual(stats["win_rate"], 0.5)
        for bad in ([games[0], games[0]], [game(0, 3), game(1, 1)]):
            with self.assertRaises(ValueError):
                b.score(bad, 900001, 1, "arena")
        games[1]["players"][5]["name"] = "astra"
        with self.assertRaises(ValueError):
            b.score(games, 900001, 2, "arena")

    def test_dependency_parser(self):
        self.assertEqual(list(b.native.parse_deps("unit: C:/one/two.cpp C:/a\\ b/h.hpp \\\n C:/a/hi\\#$$.h\n")),
                         ["C:/one/two.cpp", "C:/a b/h.hpp", "C:/a/hi#$.h"])


# A clock-independent instrument, NOT an entrant. It checks private static state, SDK
# globals and spawn masking. A bad action and an otherwise-valid a.ok=false distinguish
# the actual wire protocol from a tempting direct Bot::decide -> Game::step shortcut.
FIXTURE = r'''
#include "dart.hpp"
#include "detail/test header.hpp"
static int inits=0, calls=0, owner=-1;
struct Fixture {
    void init(const dart::GameInfo& gi) {
        if (++inits!=1 || gi.n!=6 || gi.step_ms!=10 || gi.first_ms!=1000 || &gi!=&dart::info()) throw 1;
        owner=gi.seat;
        for (int i=0;i<6;++i) {
            const bool solo=i==5*gi.cfg.solo_side;
            if (gi.names[i]!=(solo?"astra-exrl":"astra")) throw 2;
            if (gi.team[i]!=gi.team[owner] && (gi.spx[i]!=-1 || gi.base_x[i]!=-1 || gi.M().spx[3][i]!=-1)) throw 3;
        }
    }
    dart::Action decide(const dart::Obs& ob) {
        if (calls++!=ob.t || ob.seat!=owner || dart::info().seat!=owner) throw 4;
        dart::Action a;
        const auto& self=ob.me();
        a.mx=dart::info().M().width()/2-self.x; a.my=dart::info().M().height()/2-self.y;
        a.ax=a.mx; a.ay=a.my;
        for (int i=0;i<ob.n;++i) if (ob.p[i].vis && ob.p[i].alive && ob.p[i].team!=self.team) {
            a.ax=ob.p[i].x-self.x; a.ay=ob.p[i].y-self.y; break;
        }
        a.act=(ob.t+owner+TEST_OFFSET)%11==0 ? dart::A_THROW : ((ob.t+owner)%7==0 ? dart::A_MELEE : dart::A_NONE);
        if (ob.t==2) a.act=5;
        a.ok=false; // ignored by the real executable's six-integer protocol
        a.msg=100+owner; return a;
    }
};
DART_MAIN(Fixture)
'''


@unittest.skipUnless(INTEGRATION and os.name == "nt", "use --integration on Windows/MinGW")
class RealReferee(unittest.TestCase):
    def test_deterministic_replays_and_frozen_headers(self):
        cxx = b.challenge.build.find_cxx()
        with tempfile.TemporaryDirectory(prefix="exrl test fixture ") as td:
            root = Path(td)
            src = root / "fixture.cpp"
            src.write_text(FIXTURE, encoding="utf-8")
            detail = root / "detail"
            detail.mkdir()
            (detail/"test header.hpp").write_text('#include "nested.hpp"\n', encoding="utf-8")
            nested = detail/"nested.hpp"
            nested.write_text("#define TEST_OFFSET 1\n", encoding="utf-8")
            files = b.native.submission(cxx, src)
            self.assertEqual(set(files), {"submission/fixture.cpp", "sdk/dart.hpp", "submission/detail/test header.hpp", "submission/detail/nested.hpp"})
            nested.write_text("#define TEST_OFFSET 2\n", encoding="utf-8")
            self.assertNotEqual(b.native.signature(files), b.native.signature(b.native.submission(cxx, src)))
            # Only dependency discovery can run on stale frozen bytes; no official game is played.
            with self.assertRaisesRegex(SystemExit, "mismatch"):
                b.main([str(src), "--mode", "official", "--final-sha256", b.native.signature(files)])
            arena = b.challenge.compile_program("arena", cxx)
            host = b.native.cached_build(cxx, b.native.HERE/"inline_game.cpp", b.native.HOST_FLAGS, ".exe")
            bot = b.native.cached_build(cxx, src, b.challenge.build.BOT_FLAGS, ".exe")
            dll = b.native.cached_build(cxx, src, b.native.DLL_FLAGS, ".dll")
            ref, fast = root/"ref", root/"fast"
            ref.mkdir(); fast.mkdir()
            first, pairs = 900001, 2
            b.run_arena(arena, bot, bot, b.schedule("dev", first, pairs), 2, ref, True)
            b.run_inline(host, dll, dll, first, pairs, 2, fast, True)
            def records(folder, backend):
                data = [json.loads(line) for line in (folder/"games.jsonl").read_text(encoding="utf-8").splitlines()]
                result = b.score(data, first, pairs, backend)
                self.assertEqual((result["solo_invalid"], result["clone_invalid"]), (4,20))
                if backend == "arena":
                    self.assertEqual((result["solo_timeouts"], result["clone_timeouts"]), (0,0))
                    self.assertTrue(all(p["status"] == "ok" for g in data for p in g["players"]))
                return sorted(data, key=lambda g:g["id"])
            a, d = records(ref, "arena"), records(fast, "inline")
            for x,y in zip(a,d):
                for field in ("id", "seed", "winner", "steps", "digest"):
                    self.assertEqual(x[field], y[field])
                fname = f"g{x['id']}.txt"
                # Compare EVERY replay byte, including masked inputs' resulting actions,
                # all intermediate states, events, invalids and the final engine digest.
                rp, fp = ref/"replays"/fname, fast/"replays"/fname
                if b.native.sha(rp) != b.native.sha(fp):
                    left, right = rp.read_bytes().splitlines(keepends=True), fp.read_bytes().splitlines(keepends=True)
                    first_diff = next(((i, a[:160], z[:160]) for i,(a,z) in enumerate(zip(left,right), 1) if a != z), None)
                    self.fail(f"{fname}: {len(left)}/{len(right)} lines, first difference: {first_diff}")
                print(f"paired digest {x['seed']} side {x['id']%2}: {x['digest']} ({x['steps']} steps)")


if __name__ == "__main__":
    unittest.main()
