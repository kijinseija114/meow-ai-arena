#include "../fable_radio.hpp"
#include "glm_team_policy.inc"

struct QualifierTeamGLM : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        record(o, a);
        return a;
    }
};
DART_MAIN(QualifierTeamGLM)
