"""Use one price list to edit blueprints in the browser, export presets and inspect quotes."""
import argparse
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .design import catalog, preset_design, quote
    from .web_matches import BattleBusy, BattleStore
else:
    from design import catalog, preset_design, quote
    from web_matches import BattleBusy, BattleStore


ROOT = Path(__file__).resolve().parent
ASSETS = {"shipyard.html": "text/html", "shipyard.js": "text/javascript", "shipyard.css": "text/css",
          "battle.html": "text/html", "battle.js": "text/javascript", "battle.css": "text/css",
          "arena-ui.css": "text/css", "arena-nav.js": "text/javascript",
          "viewer.html": "text/html", "viewer.css": "text/css", "viewer.js": "text/javascript",
          "sample-replay.js": "text/javascript", "voxel-models.js": "text/javascript", "sea-scene.js": "text/javascript"}


def parse_json(raw):
    def invalid(token):
        raise ValueError(f"invalid JSON number: {token}")
    return json.loads(raw, parse_float=Decimal, parse_constant=invalid)


def read_json(path):
    return parse_json(Path(path).read_text(encoding="utf-8-sig"))


class YardHandler(BaseHTTPRequestHandler):
    battles = BattleStore()

    def local_api(self):
        # Only a local host may expose installed players or start their processes.
        host = self.headers.get("Host", "").lower()
        local_hosts = ("127.0.0.1", "localhost", "[::1]")
        port = self.server.server_port
        if host not in {f"{name}:{port}" for name in local_hosts} and not (port == 80 and host in local_hosts):
            self.send_json(403, {"error": "请通过本机地址访问"})
            return False
        origin = self.headers.get("Origin")
        if ((origin is not None and origin != "http://" + host)
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            self.send_json(403, {"error": "请从本地竞技场页面访问"})
            return False
        return True

    def edition(self):
        query = parse_qs(urlsplit(self.path).query)
        value = query.get("rules", ["6"])
        if value not in (["5"], ["6"]):
            raise ValueError("rules must be 5 or 6")
        return int(value[0])

    def respond(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, data):
        raw = json.dumps(data, allow_nan=False, ensure_ascii=False).encode("utf-8")
        self.respond(status, raw, "application/json")

    def do_GET(self):
        route = urlsplit(self.path).path
        if route in ("/api/battle-options", "/api/battles") or route.startswith("/api/battles/"):
            if not self.local_api():
                return
            try:
                if route == "/api/battle-options":
                    self.send_json(200, self.battles.options())
                elif route == "/api/battles":
                    self.send_json(200, {"battles": self.battles.list()})
                else:
                    parts = route.split("/")
                    if len(parts) == 4:
                        self.send_json(200, self.battles.get(parts[3]))
                    elif len(parts) == 5 and parts[-1] == "replay":
                        path = self.battles.replay_path(parts[3])
                        with path.open("rb") as replay:
                            self.send_response(200)
                            self.send_header("Content-Type", "application/json; charset=utf-8")
                            self.send_header("Content-Length", str(path.stat().st_size))
                            self.end_headers()
                            shutil.copyfileobj(replay, self.wfile)
                    else:
                        raise FileNotFoundError
            except FileNotFoundError:
                self.send_json(404, {"error": "未找到该对局或回放"})
            return
        if route == "/api/catalog":
            try:
                self.send_json(200, catalog(version=self.edition()))
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        asset = route.removeprefix("/")
        if not asset:
            asset = "shipyard.html" if "rules" in parse_qs(urlsplit(self.path).query) else "battle.html"
        if asset not in ASSETS:
            self.send_error(404)
            return
        self.respond(200, (ROOT/asset).read_bytes(), ASSETS[asset])

    def do_POST(self):
        route = urlsplit(self.path).path
        if route not in ("/api/quote", "/api/battles"):
            self.send_error(404)
            return
        if route == "/api/battles":
            if not self.local_api():
                return
            if self.headers.get_content_type() != "application/json":
                self.send_json(415, {"error": "对局配置须使用 application/json"})
                return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 256*1024:
                raise ValueError("请求大小须在 1 字节至 256 KiB 之间")
            payload = parse_json(self.rfile.read(size).decode("utf-8-sig"))
            if route == "/api/battles":
                self.send_json(202, self.battles.start(payload))
            else:
                self.send_json(200, quote(payload, version=self.edition()).to_dict())
        except BattleBusy as exc:
            self.send_json(409, {"error": str(exc)})
        except (ValueError, UnicodeError, RecursionError) as exc:
            self.send_json(400, {"error": str(exc)})
        except (OSError, RuntimeError) as exc:
            self.send_json(500, {"error": str(exc)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command")
    server = subs.add_parser("serve", help="open the local blueprint editor")
    server.add_argument("--port", type=int, default=8765)
    form = subs.add_parser("preset", help="export an editable standard blueprint")
    form.add_argument("hull", choices=("dd", "cl", "ca", "bc", "bb", "cve", "cv"))
    cost = subs.add_parser("quote", help="calculate the price, weight breakdown and effective stats")
    cost.add_argument("blueprint", type=Path)
    items = subs.add_parser("catalog", help="list hardware, prices, weights, ranges and presets")
    for command in (form, cost, items):
        command.add_argument("-o", "--output", type=Path)
        command.add_argument("--rules", type=int, choices=(5,6), default=6)
    args = parser.parse_args()
    try:
        if args.command in (None, "serve"):
            with ThreadingHTTPServer(("127.0.0.1", getattr(args, "port", 8765)), YardHandler) as httpd:
                print(f"Warship Arena: http://127.0.0.1:{httpd.server_port}/", flush=True)
                httpd.serve_forever()
            return
        if args.command == "preset":
            data = preset_design(args.hull, version=args.rules)
        elif args.command == "quote":
            data = quote(read_json(args.blueprint), version=args.rules).to_dict()
        else:
            data = catalog(version=args.rules)
        output = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.write_text(output, encoding="utf-8")
        else:
            print(output, end="")
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
