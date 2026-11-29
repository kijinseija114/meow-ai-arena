"""Check what a contestant receives when the public workspace is distributed."""
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

if __package__:
    from .build import SUFFIX, compile_cpp, compiler
    from .pack_workspace import PUBLIC_FILES
else:
    from build import SUFFIX, compile_cpp, compiler
    from pack_workspace import PUBLIC_FILES


KIT = Path(__file__).resolve().parent
TRAINER_NAMES = ("weak", "sparring", "baseline", "strong")
TRAINER_PATHS = {f"bots/{name}{SUFFIX}" for name in TRAINER_NAMES}


class WorkspacePackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.temp = Path(temp.name).resolve()
        # Package from a disposable organizer tree, including files a player
        # might have created locally. Neither packaging nor this fixture should
        # change the real player workspace during test discovery.
        cls.organizer = cls.temp / "source" / "warship"
        for name in (*PUBLIC_FILES, "pack_workspace.py", "test_agent_contract.py", "workspace/README.md"):
            destination = cls.organizer / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(KIT / name, destination)
        shutil.copy2(KIT.parent / "LICENSE", cls.organizer.parent / "LICENSE")
        work = cls.organizer / "workspace"
        try:
            cls.build_env = dict(os.environ, CXX=str(compiler()))
        except ValueError as exc:
            raise unittest.SkipTest(str(exc))
        # Reuse cached builds from the host tree instead of recompiling every
        # trainer in each temporary tree. The organizer still packages real binaries.
        (cls.organizer / "build").mkdir()
        for name in TRAINER_NAMES:
            source = KIT / f"{name}.cpp"
            shutil.copy2(source, cls.organizer / source.name)
            shutil.copy2(source, work / source.name)  # public copy left by the previous kit
            binary = compile_cpp(source)
            shutil.copy2(binary, cls.organizer / "build" / binary.name)
        for filename in ("player.cpp", "agent-notes.md", "build/cache.exe", "replays/private.json"):
            target = work / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("private test fixture", encoding="utf-8")
        cls.archive = cls.temp / "contestant.zip"
        subprocess.run([sys.executable, cls.organizer / "pack_workspace.py", "-o", cls.archive],
                       cwd=cls.temp, env=cls.build_env, stdout=subprocess.DEVNULL, check=True, timeout=180)
        extracted = cls.temp / "delivery"
        with ZipFile(cls.archive) as archive:
            cls.names = [f.filename for f in archive.infolist() if not f.is_dir()]
            # zipfile may drop Unix execute bits; this exercises the same alias
            # resolver contestants use after a standard-library extraction.
            archive.extractall(extracted)
        cls.delivery = extracted / "workspace"

    def test_archive_matches_the_copyable_kit_and_excludes_private_files(self):
        required = {"README.md", "prompt.md", "rules.md", "PROTOCOL.md", "warship.hpp", "template.cpp",
                    "match.py", "build.py", "shipyard.py", "check_protocol.py",
                    "viewer.html", "shipyard.html", "LICENSE"} | TRAINER_PATHS
        self.assertEqual(len(self.names), len(set(self.names)))
        names = set()
        for member in self.names:
            path = PurePosixPath(member)
            self.assertEqual(path.parts[0], "workspace", member)
            self.assertNotIn("..", path.parts)
            name = path.relative_to("workspace")
            names.add(str(name))
            self.assertTrue(set(name.parts).isdisjoint({"build", "dist", "replays", "results", "__pycache__"}),
                            member)
            # Compare native binaries to the same invocation's physical kit.
            # The committed portable files must also be current in a fresh checkout.
            origin = self.organizer if str(name) in TRAINER_PATHS else KIT
            self.assertEqual((self.delivery / name).read_bytes(), (origin / "workspace" / name).read_bytes(), member)
        self.assertFalse(required - names, sorted(required - names))
        self.assertEqual({n for n in names if n.endswith((".cc", ".cpp", ".cxx"))}, {"template.cpp"})
        self.assertEqual({n for n in names if n.startswith("bots/")}, TRAINER_PATHS)
        self.assertTrue(names.isdisjoint({"player.cpp", "agent-notes.md", "test_workspace_package.py"}))
        with ZipFile(self.archive) as archive:
            for name in TRAINER_PATHS:
                mode = archive.getinfo("workspace/" + name).external_attr >> 16
                self.assertTrue(mode & 0o100, name)
                if os.name == "posix":
                    self.assertTrue(os.access(self.organizer / "workspace" / name, os.X_OK), name)

    def test_default_output_preserves_organizer_and_player_sources(self):
        subprocess.run([sys.executable, self.organizer / "pack_workspace.py"],
                       cwd=self.temp, env=self.build_env, stdout=subprocess.DEVNULL, check=True, timeout=180)
        default_zip = self.organizer / "dist" / "warship-workspace.zip"
        with ZipFile(default_zip) as archive:
            self.assertCountEqual(archive.namelist(), self.names)
        work = self.organizer / "workspace"
        self.assertEqual({p.name for p in work.rglob("*.cpp")}, {"player.cpp", "template.cpp"})
        for name in TRAINER_NAMES:
            self.assertEqual((self.organizer / f"{name}.cpp").read_bytes(), (KIT / f"{name}.cpp").read_bytes())
        self.assertEqual((self.organizer / "workspace/player.cpp").read_text(encoding="utf-8"),
                         "private test fixture")

    def test_public_documentation_and_html_links_resolve_in_the_delivery(self):
        for doc in self.delivery.rglob("*"):
            if doc.suffix not in (".md", ".html"):
                continue
            content = doc.read_text(encoding="utf-8")
            pattern = r"\]\(([^)]+)\)" if doc.suffix == ".md" else r'(?:src|href)="([^"]+)"'
            for target in re.findall(pattern, content):
                url = urlsplit(target)
                if url.scheme or url.netloc or not url.path:
                    continue
                with self.subTest(doc=doc.name, target=target):
                    path = (doc.parent / unquote(url.path)).resolve()
                    self.assertIn(self.delivery, path.parents)
                    self.assertTrue(path.exists(), target)

    def test_delivered_referee_and_shipyard_can_run_outside_the_repository(self):
        # Ignore PYTHONPATH and user-installed modules when reading the packed referee.
        subprocess.run([sys.executable, "-Es", "-m", "unittest", "check_protocol.ActionPacketTests"],
                       cwd=self.delivery, capture_output=True, check=True, timeout=15)
        catalog = self.temp / "catalog.json"
        subprocess.run([sys.executable, "-Es", "shipyard.py", "catalog", "-o", catalog],
                       cwd=self.delivery, capture_output=True, check=True, timeout=15)
        self.assertEqual(set(json.loads(catalog.read_bytes())["presets"]),
                         {"dd", "cl", "ca", "bc", "bb", "cve", "cv"})

    def test_all_trainer_aliases_play_without_a_cpp_compiler(self):
        cmd = [sys.executable, "-Es", "match.py", "ffa", *TRAINER_NAMES, "--ships", "dd", "dd", "dd", "dd",
               "--seed", "7", "--step-ms", "1000", "--no-replay"]
        result = subprocess.run(cmd, cwd=self.delivery, capture_output=True, text=True, timeout=90,
                                env=dict(os.environ, CXX=str(self.temp / "no-compiler")))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for seat, name in enumerate(TRAINER_NAMES):
            self.assertIn(f"{seat}: {name} (DD)", result.stdout)
        self.assertFalse((self.delivery / "build").exists())


if __name__ == "__main__":
    unittest.main()
