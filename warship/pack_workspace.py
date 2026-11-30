"""Refresh the standalone contestant workspace and make its distribution ZIP."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from .build import SUFFIX, TRAINERS, compile_cpp
else:
    from build import SUFFIX, TRAINERS, compile_cpp


ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT / "workspace"
DEFAULT_ZIP = ROOT / "dist" / "warship-workspace.zip"

# Only these public files may enter the archive, even after a contestant has
# written a player, notes, replays or build caches inside the workspace.
PUBLIC_FILES = (
    "prompt.md", "rules.md", "PROTOCOL.md", "warship.hpp", "template.cpp",
    "match.py", "build.py", "protocol.py", "simulation.py", "fleet.py",
    "weapons.py", "aviation.py", "design.py", "shipyard.py", "web_matches.py",
    "deployment.json", "designs/example-fleet.json", "designs/seven-presets.json",
    "shipyard.html", "shipyard.css", "shipyard.js",
    "arena-ui.css", "arena-nav.js", "battle.html", "battle.css", "battle.js",
    "viewer.html", "viewer.css", "viewer.js", "voxel-models.js", "sea-scene.js",
    "sample-replay.js",
)


@contextmanager
def publish(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as staging:
        temporary = Path(staging) / destination.name
        yield temporary
        temporary.replace(destination)


def pack_workspace(output):
    sources = {name: ROOT / name for name in PUBLIC_FILES}
    sources.update({
        "README.md": WORKSPACE / "README.md",
        "LICENSE": ROOT.parent / "LICENSE",
        "check_protocol.py": ROOT / "test_agent_contract.py",
    })
    binaries = {f"bots/{name}{SUFFIX}": compile_cpp(ROOT / f"{name}.cpp") for name in TRAINERS}
    sources.update(binaries)
    with publish(output) as temporary, ZipFile(temporary, "w") as archive:
        for name, source in sorted(sources.items()):
            data = source.read_bytes()
            destination = WORKSPACE / name
            mode = 0o755 if name in binaries else 0o644
            if source != destination and (not destination.is_file() or destination.read_bytes() != data):
                with publish(destination) as copy:
                    copy.write_bytes(data)
                    if os.name == "posix":
                        copy.chmod(mode)
            elif name in binaries and os.name == "posix" and not os.access(destination, os.X_OK):
                destination.chmod(mode)
            # Fixed metadata makes an unchanged package byte-identical across runs.
            entry = ZipInfo("workspace/" + name)
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
        # Migrate workspaces produced by the earlier source-based release.
        for name in TRAINERS:
            (WORKSPACE / f"{name}.cpp").unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, default=DEFAULT_ZIP,
                        help="destination ZIP (default: warship/dist/warship-workspace.zip)")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".zip":
        parser.error("output filename must end in .zip")
    try:
        pack_workspace(args.output)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
