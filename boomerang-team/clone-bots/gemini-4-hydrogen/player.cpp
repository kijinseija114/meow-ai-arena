#include "../fable_radio.hpp"
#include "hydrogen_team_policy.inc"

struct QualifierTeamHydrogen : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        hist_act[o.t % MAX_HIST] = a;
        return a;
    }
};
DART_MAIN(QualifierTeamHydrogen)
