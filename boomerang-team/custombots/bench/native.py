"""GCC dependency fingerprints and content-addressed native builds for the benchmark."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

import build_engine as build

HERE = Path(__file__).resolve().parent
SDK = (build.WS / "dart.hpp").resolve()
CACHE = build.WS / "build" / "exrl-bench"
DLL_FLAGS = ["-std=c++17", "-O2", "-shared", "-static", "-s", "-include", (HERE / "inline_seat.hpp").as_posix()]
HOST_FLAGS = [*build.BOT_FLAGS, "-municode"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@lru_cache(None)
def compiler_id(cxx):
    version = subprocess.check_output([cxx, "--version"], text=True, encoding="utf-8", errors="replace").splitlines()[0]
    return {"path": str(Path(cxx).resolve()), "version": version, "sha256": sha(Path(cxx))}


def parse_deps(text):
    # -MT writes our fixed target. GCC escapes spaces, #, tab and $ in make output.
    text = text.replace("\\\r\n", " ").replace("\\\n", " ").strip()
    if not text.startswith("unit:"):
        raise ValueError("Malformed GCC dependency list")
    for token in re.findall(r"(?:\\[ \t#]|[^\s])+", text[5:]):
        yield re.sub(r"\\([ \t#])", r"\1", token).replace("$$", "$")


def inputs(cxx, source, flags):
    """Use the actual preprocessor, not a regex: nested/conditional/quoted headers count."""
    source = source.resolve()
    with tempfile.TemporaryDirectory(prefix="exrl-deps-") as tmp:
        work = Path(tmp)
        dep = work / "unit.d"
        build.run_compile(cxx, [*flags, "-I", build.WS.as_posix(), "-MM", "-MT", "unit", "-MF", dep.as_posix(),
                                source.as_posix()], work, "dependency scan")
        deps = {(work / path).resolve() for path in parse_deps(dep.read_text(encoding="utf-8"))}
    if source not in deps:
        raise ValueError("Source absent from GCC's dependency report")
    return {p: sha(p) for p in sorted(deps)}


def submission(cxx, source):
    source = source.resolve()  # Normalize Windows 8.3 aliases before computing relative keys.
    if source.suffix.lower() == ".exe":
        return {"binary/" + source.name: sha(source)}
    return submission_manifest(source, inputs(cxx, source, build.BOT_FLAGS))


def submission_manifest(source, hashes):
    if SDK not in hashes:
        raise ValueError("Source must use this competition's workspace/dart.hpp")
    result = {}
    for path, digest in hashes.items():
        if path == SDK:
            name = "sdk/dart.hpp"
        else:
            try:
                relative = os.path.relpath(path, source.parent)
            except ValueError:  # Relative paths across Windows drives do not exist.
                relative = str(path)
            name = "submission/" + Path(relative).as_posix()
        result[name] = digest
    return dict(sorted(result.items()))


def cached_build(cxx, source, flags, suffix):
    source = source.resolve()
    before = inputs(cxx, source, flags)
    key = signature([compiler_id(cxx), flags, str(source), {str(p): h for p, h in before.items()}])
    CACHE.mkdir(parents=True, exist_ok=True)
    binary = CACHE / (source.stem + "-" + key[:24] + suffix)
    if not binary.is_file():
        print(f"Building {binary.name} ...", flush=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            work = Path(tmp)
            dest = work / ("program" + suffix)
            build.run_compile(cxx, [*flags, "-I", build.WS.as_posix(), source.as_posix(), "-o", dest.as_posix()], work, source.name)
            if before != inputs(cxx, source, flags):
                raise RuntimeError("Source or a transitive header changed during compilation")
            try:
                dest.rename(binary)
            except FileExistsError:  # Another run atomically published the same build.
                pass
    return binary
