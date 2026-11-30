"""Adapt Hydrogen's qualifier team-mode and position decoder to the clone match."""
from pathlib import Path
import sys


def prepare(output: Path) -> None:
    folder = Path(__file__).resolve().parent
    original = folder.parents[2] / "boomerang/bots" / folder.name / "player.cpp"
    policy = original.read_text(encoding="utf-8")
    start = policy.index("    i64 encode_msg(")
    end = policy.index("    // Predict action for non-self player", start)
    # Its position predictor can use Fable position packets. Throw/dash endpoints
    # are consumed separately by FableRadio and must never be mistaken for peers.
    policy = policy[:start] + """    bool decode_msg(const GameInfo& gi, i64 msg, i64, i64& ox, i64& oy) const {
        if ((msg >> 14) != clone_team::Position) return false;
        ox = (msg & 127) * 250 + 125;
        oy = ((msg >> 7) & 127) * 250 + 125;
        return ox < gi.M().width() && oy < gi.M().height();
    }

""" + policy[end:]
    # Enable only the position receiver and friendly-fire checks in elimination.
    # Keep the qualifier's search budget, number of models and aiming decisions.
    policy = policy.replace("if (cf.mode == M_TEAM && o.t > 0)",
                            "if (cf.mode == M_ELIM && o.n > 2 && o.t > 0)")
    policy = policy.replace("if (g.cf.mode != M_TEAM) return false;",
                            "if (g.cf.mode != M_ELIM || g.n <= 2) return false;")
    policy = policy.replace("const i64 my_msg = encode_msg(gi, me, o.t);", "")
    policy = policy.replace("best_act.msg = my_msg;", "").replace("best.msg = my_msg;", "")
    output.write_text(policy.replace("DART_MAIN(Bot)", ""), encoding="utf-8")


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
