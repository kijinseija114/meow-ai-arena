"""Adapt the qualifier's target selection and history length for clone matches."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    source = Path(__file__).resolve().parents[3] / "boomerang/bots/deepseek-v4.1-flash/player.cpp"
    policy = source.read_text(encoding="utf-8")
    # The archive already models teammates as non-attacking players. Keep them in
    # the physics simulation (friendly darts still hurt), but never select them
    # as the nearest adversary, a melee target, or a throwing target.
    edits = (
        ("static const int MAXH = 900;", "", 1),
        ("    Config cf;", "    Config cf;\n    i64 MAXH = 0;", 1),
        ("        cf = gi.cfg;", "        cf = gi.cfg;\n        MAXH = cf.steps + 1;", 1),
        ("!haveP[T0] || T0 >= MAXH", "T0 >= MAXH || !haveP[T0]", 1),
        # The SDK includes friendly eliminations in kills and separately in k_team.
        ("g.p[seat].kills", "(g.p[seat].kills - g.p[seat].k_team)", 3),
        ("if (k == seat || !g.p[k].alive) continue;",
         "if (k == seat || is_mate(info(), k) || !g.p[k].alive) continue;", 2),
        ("if (!base.p[k].alive || base.p[k].unknown) continue;",
         "if (is_mate(info(), k) || !base.p[k].alive || base.p[k].unknown) continue;", 1),
        ("if (k == seat || !base.p[k].alive || base.p[k].unknown || hiddenEst[k]) continue;",
         "if (k == seat || is_mate(info(), k) || !base.p[k].alive || base.p[k].unknown || hiddenEst[k]) continue;", 3),
        ("DART_MAIN(Bot)", "", 1),
    )
    for original, replacement, count in edits:
        if policy.count(original) != count:
            raise ValueError(f"Unexpected DeepSeek source while adapting {original!r}")
        policy = policy.replace(original, replacement)
    output.write_text(policy, encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
