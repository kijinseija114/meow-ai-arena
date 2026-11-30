"""Route Grok's qualifier teammate position predictor through the Fable radio."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    folder = Path(__file__).resolve().parent
    original = folder.parents[2] / "boomerang/bots" / folder.name / "player.cpp"
    policy = original.read_text(encoding="utf-8")
    start = policy.index("            if ((msg & (1 << 15)) == 0) continue;")
    end = policy.index("            if (spd_len(mx - g.p[k].x", start)
    policy = policy[:start] + """            if ((msg >> 14) != clone_team::Position) continue;
            i64 mx = (msg & 127) * 250 + 125 + g.p[k].vx;
            i64 my = ((msg >> 7) & 127) * 250 + 125 + g.p[k].vy;
""" + policy[end:]
    start = policy.index("    i64 pack_msg(")
    end = policy.index("    Action decide(", start)
    policy = policy[:start] + policy[end:]
    policy = policy.replace("a.msg = pack_msg(o.me(), o.my_dart(), -1);", "")
    policy = policy.replace("best.msg = pack_msg(now.p[seat], now.d[seat], tgt);", "")
    output.write_text(policy.replace("DART_MAIN(Bot)", ""), encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
