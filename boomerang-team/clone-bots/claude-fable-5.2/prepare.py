"""Size the qualifier's history for the elimination match's longer clock."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    source = Path(__file__).resolve().parents[3] / "boomerang/bots/claude-fable-5.2/player.cpp"
    policy = source.read_text(encoding="utf-8")
    edits = (
        ("const int MAXT = 1100;", ""),
        ("Player hp[MAXT];", "i64 MAXT = 0;\n    std::vector<Player> hp;"),
        ("Dart hd[MAXT];", "std::vector<Dart> hd;"),
        ("Action ha[MAXT];", "std::vector<Action> ha;"),
        ("i64 prx[MAXP][MAXT], pry[MAXP][MAXT];", "std::vector<i64> prx[MAXP], pry[MAXP];"),
        ("bool prv[MAXP][MAXT] = {};", "std::vector<bool> prv[MAXP];"),
        ("me = gi.seat; N = gi.n; cf = gi.cfg;",
         "me = gi.seat; N = gi.n; cf = gi.cfg;\n"
         "        MAXT = cf.steps + 2;\n"
         "        hp.resize(MAXT); hd.resize(MAXT); ha.resize(MAXT);\n"
         "        for (int k = 0; k < N; ++k) {\n"
         "            prx[k].resize(MAXT); pry[k].resize(MAXT); prv[k].assign(MAXT, false);\n"
         "        }"),
        ("DART_MAIN(Bot)", ""),
    )
    for old, new in edits:
        if policy.count(old) != 1:
            raise ValueError(f"Archived Fable no longer matches {old!r}")
        policy = policy.replace(old, new)
    output.write_text(policy, encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
