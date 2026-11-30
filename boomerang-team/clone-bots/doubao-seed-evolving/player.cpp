#include "../fable_radio.hpp"

#pragma push_macro("DART_MAIN")
#undef DART_MAIN
#define DART_MAIN(BotType)
#include "../../../boomerang/bots/doubao-seed-evolving/player.cpp"
#pragma pop_macro("DART_MAIN")

namespace {
struct TeamDoubao : Bot {
    clone_team::FableRadio radio;
    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        ha[(hcnt - 1) % HIST] = a;
        return a;
    }
};
}
DART_MAIN(TeamDoubao)
