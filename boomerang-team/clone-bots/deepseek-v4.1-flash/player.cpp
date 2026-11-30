#include "../fable_radio.hpp"
#include "deepseek_team_policy.inc"

struct QualifierTeamDeepSeek : Bot {
    clone_team::FableRadio radio;

    Action decide(const Obs& o) {
        Action a = radio.coordinate(info(), o, Bot::decide(o));
        myA[o.t] = a;  // Reconstruct past states with the action submitted to the referee.
        return a;
    }
};

DART_MAIN(QualifierTeamDeepSeek)
