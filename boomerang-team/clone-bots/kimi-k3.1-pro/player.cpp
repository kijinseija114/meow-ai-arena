#include "../fable_radio.hpp"
#include "kimi_team_policy.inc"

struct QualifierTeamKimi : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        ha[o.t] = a;  // Delay compensation must replay the action actually sent.
        return a;
    }
};
DART_MAIN(QualifierTeamKimi)
