#include "../fable_radio.hpp"
#include "fable_team_policy.inc"

struct QualifierTeamFable : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        Action action = radio.coordinate(info(), o, Bot::decide(o));
        ha[o.t] = action;
        return action;
    }
};
DART_MAIN(QualifierTeamFable)
