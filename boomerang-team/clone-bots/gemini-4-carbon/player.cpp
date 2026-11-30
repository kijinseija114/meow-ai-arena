#include "../fable_radio.hpp"

#pragma push_macro("DART_MAIN")
#undef DART_MAIN
#define DART_MAIN(BotType)
#include "../../../boomerang/bots/gemini-4-carbon/player.cpp"
#pragma pop_macro("DART_MAIN")

namespace {
struct QualifierTeamCarbon : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        // The qualifier has a separate position-only reader in M_TEAM.
        // Translate position packets for it and leave the intent packets to radio.
        Action action;
        const GameInfo& gi = info();
        if (gi.cfg.mode == M_TEAM) {
            Obs local = o;
            for (int k = 0; k < o.n; ++k) {
                if (!is_mate(gi, k)) continue;
                const i64 msg = o.p[k].msg;
                local.p[k].msg = (msg >> 14) == clone_team::Position
                    ? encode_team_msg(gi, (msg & 127) * 250 + 125, ((msg >> 7) & 127) * 250 + 125)
                    : 0;
            }
            action = Bot::decide(local);
        } else {
            action = Bot::decide(o);
        }
        action = radio.coordinate(gi, o, action);
        my_act_hist[o.t] = action;
        return action;
    }
};
}
DART_MAIN(QualifierTeamCarbon)
