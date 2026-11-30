"""Size GLM's qualifier history and player arrays for the team referee."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    folder = Path(__file__).resolve().parent
    original = folder.parents[2] / "boomerang/bots" / folder.name / "player.cpp"
    policy = original.read_text(encoding="utf-8")
    for array in ("dmap", "lastx", "lasty", "lastt", "ever_seen", "softx", "softy", "eidx", "ed"):
        policy = policy.replace(f"{array}[8]", f"{array}[MAXP]")
    edits = (
        ("static const int HN = 950;", "int HN = 0;"),
        ("HRec hist[HN];", "std::vector<HRec> hist;"),
        ("void init(const GameInfo& gi) {", """void init(const GameInfo& gi) {
        HN = static_cast<int>(gi.cfg.steps) + 1;
        hist.resize(HN);"""),
        # Keep allies in the physical prediction (including dodging friendly darts)
        # but do not model a teammate deliberately aiming a phantom shot at us.
        ("if (enemy_throws && P.st", "if (enemy_throws && !is_mate(info(), k) && P.st"),
        ("DART_MAIN(Bot)", ""),
    )
    for before, after in edits:
        if policy.count(before) != 1:
            raise ValueError(f"Unexpected GLM qualifier source at {before!r}")
        policy = policy.replace(before, after)
    output.write_text(policy, encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
