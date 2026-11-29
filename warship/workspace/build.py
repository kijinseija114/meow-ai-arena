"""Compile a single-file C++17 player with the public Warship SDK."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

KIT = Path(__file__).resolve().parent
BUILD = KIT / "build"
SUFFIX = ".exe" if os.name == "nt" else ""
TRAINERS = ("weak", "baseline", "strong", "sparring")


def compiler():
    override = os.environ.get("CXX")
    if override:
        path = shutil.which(override)
        if path:
            return Path(path).resolve()
        raise ValueError(f"CXX compiler not found: {override}")
    for name in ("g++", "clang++"):
        if shutil.which(name):
            return Path(shutil.which(name)).resolve()
    for base in (KIT.parent / "tools/w64devkit", BUILD / "w64devkit", Path("C:/w64devkit"),
                 Path("C:/msys64/ucrt64"), Path("C:/msys64/mingw64")):
        path = base / "bin/g++.exe"
        if path.is_file():
            return path
    raise ValueError("Install g++/clang++ or set CXX to its path.")


def compile_cpp(source):
    source = Path(source).resolve()
    cxx = compiler()
    sdk = (KIT / "warship.hpp").read_bytes()
    code = source.read_bytes()
    # The strong trainer extends the published baseline. Include that dependency in the cache key.
    baseline = KIT / "baseline.cpp"
    strategy = baseline.read_bytes() if b'#include "baseline.cpp"' in code and baseline.is_file() else b""
    flags = ["-std=c++17", "-O2"]
    if os.name == "nt":
        flags.append("-static")
    key = hashlib.sha256(b"\0".join([code, sdk, strategy, str(cxx).encode(), str(flags).encode(),
                                     str(cxx.stat().st_mtime_ns).encode()])).hexdigest()[:20]
    cached = BUILD / (key + SUFFIX)
    if cached.is_file():
        return cached
    BUILD.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=BUILD) as tmp:
        work = Path(tmp)
        (work / "player.cpp").write_bytes(code)
        (work / "warship.hpp").write_bytes(sdk)
        if strategy:
            (work / "baseline.cpp").write_bytes(strategy)
        target = "bot" + SUFFIX
        env = dict(os.environ, PATH=str(cxx.parent) + os.pathsep + os.environ.get("PATH", ""))
        job = subprocess.run([str(cxx), *flags, "player.cpp", "-o", target], cwd=work, env=env,
                             stderr=subprocess.PIPE, timeout=120)
        if job.returncode:
            raise ValueError(f"{source.name}:\n" + job.stderr.decode("utf-8", "replace")[-4000:])
        try:
            os.replace(work / target, cached)
        except PermissionError:
            if not cached.is_file():  # Another match may already be running this build on Windows.
                raise
    return cached


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    try:
        binary = compile_cpp(args.source)
        if args.output:
            shutil.copy2(binary, args.output)
        print(args.output or binary)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")
