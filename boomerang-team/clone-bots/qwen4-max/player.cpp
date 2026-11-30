#include "../fable_radio.hpp"

#pragma push_macro("DART_MAIN")
#undef DART_MAIN
#define DART_MAIN(BotType)
#include "../../../boomerang/bots/qwen4-max/player.cpp"
#pragma pop_macro("DART_MAIN")

struct TeamQwen : Bot {
    clone_team::FableRadio radio;
    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        ha[o.t % RING] = a;  // Replay the action actually submitted after radio coordination.
        return a;
    }
};
DART_MAIN(TeamQwen)
