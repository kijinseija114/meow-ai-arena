"""Compare AP overpenetration thresholds with one frozen trainer and referee."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

if __package__:
    from .build import compiler
    from .design_benchmark import save
else:
    from build import compiler
    from design_benchmark import save


HERE = Path(__file__).resolve().parent
SOURCES = ("counter_benchmark.py", "design_benchmark.py", "design.py", "simulation.py",
           "fleet.py", "weapons.py", "aviation.py", "protocol.py", "match.py", "build.py",
           "strong.cpp", "baseline.cpp", "warship.hpp")
PROFILES = {"uniform3": (3, 3, 3), "uniform4": (4, 4, 4), "uniform5": (5, 5, 5),
            "caliber": (5, 5, 12)}


def freeze(source):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name in SOURCES:
            archive.writestr(name, (source/name).read_bytes())
    return buffer.getvalue()


def profile_copy(archive, path, ratios):
    path.mkdir()
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        for name in SOURCES:
            (path/name).write_bytes(files.read(name))
    # Isolate the three V6 ratios in both referee and SDK damage estimator.
    small, medium, heavy = ratios
    if small != medium:
        raise ValueError("The current SDK uses one overpenetration ratio for small and medium guns")
    py = path/"weapons.py"
    src = py.read_text(encoding="utf-8")
    for gun, ratio in zip(("SMALL", "MEDIUM", "HEAVY"), ratios):
        mount = rf"(?m)(^    {gun}: replace\({gun})([^)\n]*)(\),$)"
        def apply_ratio(match):
            fields = match[2]
            if "overpen_ratio=" in fields:
                fields = re.sub(r"overpen_ratio=\d+", f"overpen_ratio={ratio}", fields)
            else:
                fields += f", overpen_ratio={ratio}"
            return match[1] + fields + match[3]
        src, count = re.subn(mount, apply_ratio, src)
        if count != 1:
            raise ValueError(f"Cannot locate the {gun} profile in the frozen referee")
    if "V6_GUNS =" not in src:
        raise ValueError("Cannot locate the V6 gun profiles in the frozen referee")
    py.write_text(src, encoding="utf-8")
    header = path/"warship.hpp"
    src = header.read_text(encoding="utf-8")
    src, count = re.subn(r"if \(power > \(heavy \? \d+ : \d+\) \* armor\)",
                         f"if (power > (heavy ? {heavy} : {small}) * armor)", src)
    if count != 1:
        raise ValueError("Cannot locate the V6 gun estimator in the frozen SDK")
    header.write_text(src, encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    origin = parser.add_mutually_exclusive_group()
    origin.add_argument("--game-dir", type=Path, default=HERE)
    origin.add_argument("--from-report", type=Path, help="restore the exact embedded trainer and referee")
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--seeds", nargs="+", type=int, default=[7])
    parser.add_argument("--output", type=Path, default=HERE/"results/v6/overpen-sweep.json")
    args = parser.parse_args()
    if args.workers < 1 or len(args.seeds) != len(set(args.seeds)):
        parser.error("Use positive workers and distinct seeds")
    if args.from_report:
        previous = json.loads(args.from_report.read_text(encoding="utf-8"))
        archive = base64.b64decode(previous["frozen_sources_zip_b64"], validate=True)
    else:
        archive = freeze(args.game_dir)
    env = dict(os.environ, CXX=str(compiler()))
    profiles, games = {}, []
    with tempfile.TemporaryDirectory(prefix="warship-ap-") as temp:
        for name, ratios in PROFILES.items():
            case = Path(temp)/name
            profile_copy(archive, case, ratios)
            result = case/"report.json"
            subprocess.run([sys.executable, str(case/"counter_benchmark.py"), "--game-dir", str(case),
                            "--seeds", *map(str, args.seeds), "--workers", str(args.workers),
                            "--output", str(result)], check=True, env=env)
            run = json.loads(result.read_text(encoding="utf-8"))
            games.extend(dict(profile=name, **game) for game in run.pop("games"))
            profiles[name] = dict(overpen_ratio=dict(zip(("small", "medium", "heavy"), ratios)), **run)
    save(dict(frozen_sources_zip_b64=base64.b64encode(archive).decode("ascii"),
              profiles=profiles, games=games), args.output)
    print(f"Wrote {len(games)} games to {args.output}", flush=True)


if __name__ == "__main__":
    main()
