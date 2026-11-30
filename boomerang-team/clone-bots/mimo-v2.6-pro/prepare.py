"""Adapt the archived MiMo policy's seat arrays and target filter at build time."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    source = root / "boomerang/bots/mimo-v2.6-pro/player.cpp"
    policy = source.read_text(encoding="utf-8")
    edits = (
        ("memx[8], memy[8]", "memx[MAXP], memy[MAXP]"),
        ("k < 8; ++k) { memx", "k < gi.n; ++k) { memx"),
        ("int eidx[8]", "int eidx[MAXP]"),
        ("Hyp hyps[8][6]", "Hyp hyps[MAXP][6]"),
        ("k != o.seat && g.p[k].alive) eidx", "k != o.seat && !is_mate(gi, k) && g.p[k].alive) eidx"),
        ("DART_MAIN(Bot)", ""),
    )
    for original, replacement in edits:
        if policy.count(original) != 1:
            raise ValueError(f"MiMo source no longer matches the expected expression: {original}")
        policy = policy.replace(original, replacement)
    output.write_text(policy, encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
