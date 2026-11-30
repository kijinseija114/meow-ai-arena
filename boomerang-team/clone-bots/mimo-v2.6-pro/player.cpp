#include "../fable_radio.hpp"
#include "mimo_team_policy.inc"

namespace {
struct TeamMiMo : Bot {
    clone_team::FableRadio radio;
    Action decide(const Obs& o) {
        return radio.coordinate(info(), o, Bot::decide(o));
    }
};
}
DART_MAIN(TeamMiMo)
