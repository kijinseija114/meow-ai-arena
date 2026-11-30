"""Exercise the battle API, referee validation, replay publication and restart."""
from http.server import ThreadingHTTPServer
import json
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

if __package__:
    from . import web_matches
    from .shipyard import YardHandler
else:
    import web_matches
    from shipyard import YardHandler


def setup(mode="ffa"):
    return dict(mode=mode, map="skerries", seed=42,
                seats=[dict(bot="strong", design={"hull":"dd"}) for _ in range(10 if mode=="team" else 2)])


class BattleAPITests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = web_matches.BattleStore(directory.name)

        class Handler(YardHandler):
            battles = self.store

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval":.01})
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}"

    def request(self, path, body=None, headers=None):
        req = Request(self.url+path, data=json.dumps(body).encode() if body is not None else None,
                      headers={"Content-Type":"application/json", **(headers or {})})
        try:
            with urlopen(req, timeout=5) as res:
                return res.status, json.load(res)
        except HTTPError as res:
            with res:
                return res.code, json.load(res)

    def terminal(self, battle_id):
        for _ in range(400):
            code, row = self.request("/api/battles/" + battle_id)
            self.assertEqual(code,200)
            if row["status"] in ("complete","failed"):
                return row
            time.sleep(.025)
        self.fail("running battle did not finish")

    def test_options_list_local_programs_and_referee_map_geometry(self):
        root = self.store.root
        (root/"player.cpp").touch()
        (root/"players").mkdir()
        (root/"players/巡航.cpp").touch()
        (root/"players/notes.txt").touch()
        code, opts = self.request("/api/battle-options")
        self.assertEqual(code,200)
        self.assertEqual(opts["budgets"], {"team":29943,"ffa":9573})
        self.assertEqual(set(opts["bots"]), {*web_matches.BOT_LABELS,"local:player.cpp","local:players/巡航.cpp"})
        self.assertEqual(len(opts["maps"]),7)
        for chart in opts["maps"]:
            self.assertEqual(chart["team"]["size"],60000)
            self.assertEqual(len(chart["team"]["points"]),3)
            self.assertEqual(chart["ffa"]["size"],120000)
            self.assertEqual(chart["ffa"]["points"],[])

    def test_invalid_lineups_rejected_before_spawning(self):
        overlap = setup("team")
        for seat in overlap["seats"][:2]:
            seat["spawn"] = {"x":8000,"y":8000}
        file_path = setup()
        file_path["seats"][0]["bot"] = "../unlisted.exe"
        for bad in ([], {}, dict(setup(),budget=1), dict(setup(),map="missing"), dict(setup(),mode="team"),
                    dict(setup(),seed=True), file_path, overlap):
            with self.subTest(config=bad):
                code, res = self.request("/api/battles",bad)
                self.assertEqual(code,400)
                self.assertIn("error",res)
        for headers, expected in (({"Content-Type":"text/plain"},415), ({"Origin":"https://example.org"},403),
                                  ({"Host":"foreign.example"},403), ({"Sec-Fetch-Site":"cross-site"},403)):
            self.assertEqual(self.request("/api/battles",setup(),headers)[0],expected)
        self.assertEqual(self.request("/api/battles"),(200,{"battles":[]}))

    def test_running_and_terminal_records_and_replay(self):
        running, release = Event(), Event()
        def run(game, specs, replay, **kwargs):
            self.assertEqual(specs, ["strong"] * 2)
            game.tick = 80
            kwargs["on_tick"](game)
            running.set()
            if not release.wait(10):
                raise RuntimeError("test did not release the battle")
            result = {"winner":1,"tick":80,"scores":[0,1],"reason":"last_alive"}
            replay.write_text(json.dumps({"result":result}),encoding="utf-8")
            return {}, result

        with patch.object(web_matches,"run_game",side_effect=run):
            code, created = self.request("/api/battles",setup())
            try:
                self.assertEqual(code,202)
                self.assertTrue(running.wait(3))
                code, current = self.request("/api/battles/"+created["id"])
                self.assertEqual((code,current["status"],current["tick"]),(200,"running",80))
                self.assertEqual(self.request("/api/battles",setup())[0],409)
                self.assertEqual(self.request("/api/battles/"+created["id"]+"/replay")[0],404)
            finally:
                release.set()
            row = self.terminal(created["id"])
        self.assertEqual(row["status"],"complete")
        self.assertEqual(self.request(row["replay_url"]), (200, {"result":row["result"]}))
        self.assertEqual(web_matches.BattleStore(self.store.root).list(),[row])
        with patch.object(web_matches,"run_game",side_effect=ValueError("编译错误")):
            code, new = self.request("/api/battles",setup())
            self.assertEqual(code,202)
            failed = self.terminal(new["id"])
            self.assertEqual(failed["status"],"failed")
            self.assertEqual(failed["error"],"编译错误")
        self.assertEqual(web_matches.BattleStore(self.store.root).list(),[failed,row])

    def test_corrupt_history_isolated_and_replay_availability_checked(self):
        self.store.history.mkdir(parents=True)
        # Test both a truncated summary and valid JSON with incomplete fields.
        for key, data in (("a"*32, b'{"mode":'), ("b"*32, b'{}'), ("c"*32,b'[]')):
            (self.store.history/(key+".battle.json")).write_bytes(data)
            self.assertEqual(self.request("/api/battles/"+key)[0],404)
        broken = dict(id="d"*32, mode="ffa", seed=1, map="fjord", created_at="2026-11-29",
                      status="failed", error="incomplete", tick=float("nan"))
        (self.store.history/(broken["id"]+".battle.json")).write_text(json.dumps(broken), encoding="utf-8")
        self.assertEqual(self.request("/api/battles"),(200,{"battles":[]}))
        def run(game, specs, replay, **kwargs):
            result = {"winner":1,"tick":2,"reason":"elimination","scores":[0,1]}
            replay.write_text(json.dumps({"version":1, "result":result, "frames":[{"tick":0},{"tick":2}],
                                          "mode":"ffa","map":{"name":"skerries"}}),encoding="utf-8")
            return {}, result

        with patch.object(web_matches,"run_game",side_effect=run):
            code, created = self.request("/api/battles",setup())
            self.assertEqual(code,202)
            finished = self.terminal(created["id"])
        battle_id=created["id"]
        path=self.store.replay_path(battle_id)
        good=path.read_bytes()
        replay_url=finished["replay_url"]
        self.assertEqual(self.request("/api/battles/"+battle_id)[1]["replay_url"],replay_url)
        for content in (None,good[:-1],good[:-1]+b"]"):
            if content is None:
                path.unlink()
            else:
                path.write_bytes(content)
            row,=self.request("/api/battles")[1]["battles"]
            self.assertIsNone(row["replay_url"])
            self.assertEqual(row["result"],finished["result"])
            self.assertEqual(self.request(replay_url)[0],404)
            path.write_bytes(good)
            self.assertEqual(self.request("/api/battles/"+battle_id)[1]["replay_url"],replay_url)
        # Older complete records have no checksum; validate their frame trailer.
        meta=self.store.history/(battle_id+".battle.json")
        old=json.loads(meta.read_bytes())
        old.pop("replay_sha256")
        meta.write_text(json.dumps(old),encoding="utf-8")
        reopened=web_matches.BattleStore(self.store.root)
        self.assertEqual(reopened.replay_path(battle_id),path)
        path.write_bytes(good[:-10])
        self.assertIsNone(reopened.list()[0]["replay_url"])
