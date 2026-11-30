"""Prepare the archived qualifier Kimi for the clone match's full duration."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    root = Path(__file__).resolve().parents[3]
    source = root / "boomerang/bots/kimi-k3.1-pro/player.cpp"
    policy = source.read_text(encoding="utf-8")
    edits = (
        ("static constexpr int MAXT = 805;", "i64 MAXT = 0;"),
        ("std::array<Player, MAXT> hp{};", "std::vector<Player> hp;"),
        ("std::array<Dart, MAXT> hd{};", "std::vector<Dart> hd;"),
        ("std::array<Action, MAXT> ha{};", "std::vector<Action> ha;"),
        ("last_t.fill(-1000);",
         "MAXT = gi.cfg.steps + 1;\n"
         "        hp.resize(MAXT); hd.resize(MAXT); ha.resize(MAXT);\n"
         "        last_t.fill(-1000);"),
        # The archive already filters targets by team. Apply the same filter
        # when estimating whether another player might deliberately aim at us.
        ("if (threat && g.d[k].st==D_HAND", "if (threat && !is_mate(info(), k) && g.d[k].st==D_HAND"),
        ("DART_MAIN(Bot)", ""),
    )
    for original, replacement in edits:
        if policy.count(original) != 1:
            raise ValueError(f"Kimi source no longer matches the expected expression: {original}")
        policy = policy.replace(original, replacement)
    output.write_text(policy, encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
