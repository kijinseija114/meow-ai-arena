#include "../fable_radio.hpp"

#pragma push_macro("DART_MAIN")
#undef DART_MAIN
#define DART_MAIN(BotType)
#include "../../../boomerang/bots/gpt-6.2-sol/player.cpp"
#pragma pop_macro("DART_MAIN")

namespace {
struct QualifierTeamSol : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        // Sol's own reader expects a cell ID. A throw/dash endpoint is not the sender.
        Obs local = o;
        for (int k = 0; k < o.n; ++k) {
            if (!is_mate(info(), k)) continue;
            i64 msg = o.p[k].msg;
            local.p[k].msg = 0;
            if ((msg >> 14) != clone_team::Position) continue;
            int x = cell_index((msg & 127) * 250 + 125);
            int y = cell_index(((msg >> 7) & 127) * 250 + 125);
            if (x < info().M().nx && y < info().M().ny)
                local.p[k].msg = 0xA000 + y * info().M().nx + x;
        }
        V previousMove = lastMove;
        Action action = radio.coordinate(info(), o, Bot::decide(local));
        obs = &o;
        if (o.me().alive) {
            history[o.t % History].a = action;
            lastMove = action.mx || action.my ? V{action.mx, action.my}.unit() : previousMove;
        }
        return action;
    }
};
}
DART_MAIN(QualifierTeamSol)
