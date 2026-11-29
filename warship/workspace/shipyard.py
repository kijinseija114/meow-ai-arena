"""Use one price list to edit blueprints in the browser, export presets and inspect quotes."""
import argparse
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .design import catalog, preset_design, quote
else:
    from design import catalog, preset_design, quote


ROOT = Path(__file__).resolve().parent
ASSETS = {"shipyard.html": "text/html", "shipyard.js": "text/javascript", "shipyard.css": "text/css",
          "viewer.html": "text/html", "viewer.css": "text/css", "viewer.js": "text/javascript",
          "sample-replay.js": "text/javascript", "voxel-models.js": "text/javascript", "sea-scene.js": "text/javascript"}


def parse_json(raw):
    def invalid(token):
        raise ValueError(f"invalid JSON number: {token}")
    return json.loads(raw, parse_float=Decimal, parse_constant=invalid)


def read_json(path):
    return parse_json(Path(path).read_text(encoding="utf-8-sig"))


class YardHandler(BaseHTTPRequestHandler):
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
        if route == "/api/catalog":
            try:
                self.send_json(200, catalog(version=self.edition()))
            except ValueError as exc:
                self.send_json(400, {"error": str(exc)})
            return
        asset = "shipyard.html" if route == "/" else route.removeprefix("/")
        if asset not in ASSETS:
            self.send_error(404)
            return
        self.respond(200, (ROOT/asset).read_bytes(), ASSETS[asset])

    def do_POST(self):
        if urlsplit(self.path).path != "/api/quote":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 256*1024:
                raise ValueError("蓝图文件大小须在 1 字节至 256 KiB 之间")
            blueprint = parse_json(self.rfile.read(size).decode("utf-8-sig"))
            self.send_json(200, quote(blueprint, version=self.edition()).to_dict())
        except (ValueError, UnicodeError, RecursionError) as exc:
            self.send_json(400, {"error": str(exc)})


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
                print(f"Warship shipyard: http://127.0.0.1:{httpd.server_port}/", flush=True)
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
