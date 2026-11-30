#include "../fable_radio.hpp"
#include "grok_team_policy.inc"

struct QualifierTeamGrok : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        hist[ring(o.t)].a = a;
        return a;
    }
};
DART_MAIN(QualifierTeamGrok)
