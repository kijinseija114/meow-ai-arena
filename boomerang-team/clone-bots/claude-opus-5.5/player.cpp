#include "../fable_radio.hpp"

#pragma push_macro("DART_MAIN")
#undef DART_MAIN
#define DART_MAIN(BotType)
#include "../../../boomerang/bots/claude-opus-5.5/player.cpp"
#pragma pop_macro("DART_MAIN")

struct QualifierTeamOpus : Bot {
    clone_team::FableRadio radio;

    void init(const GameInfo& gi) {
        Bot::init(gi);
        // The qualifier's initializer only listed its original eight seats.
        std::fill(thrScale, thrScale + gi.n, 1.0);
    }

    Action decide(const Obs& o) {
        Action action = radio.coordinate(info(), o, Bot::decide(o));
        ha[o.t % HIST] = action;
        return action;
    }
};
DART_MAIN(QualifierTeamOpus)
