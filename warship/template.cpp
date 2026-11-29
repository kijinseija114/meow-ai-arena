// Copy to player.cpp, then run: python match.py play player.cpp sparring --ships dd ca
#include "warship.hpp"
#include <algorithm>
#include <cmath>

struct Bot {
    int center = 0;  // filled from this match's chart in init()
    void init(const warship::GameInfo& game) { center = game.size / 2; }

    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        const auto& me = o.self;
        const int x = o.visible ? o.enemy.x : center;
        const int y = o.visible ? o.enemy.y : center;
        const double distance = std::hypot(x - me.x, y - me.y);
        const double bearing = std::atan2(y - me.y, x - me.x) * 180.0 / std::acos(-1.0);
        const double turn = std::remainder(bearing - me.heading, 360.0);
        a.throttle = distance > 3000 ? 85 : 0;
        a.rudder = std::clamp(static_cast<int>(turn * 2), -45, 45);
        if (!o.visible) return a;

        // Cycle the starting mount to give each independently reloading rack a turn.
        for (std::size_t i = 0; i < o.mounts.size(); ++i) {
            const auto& m = o.mounts[(o.tick + i) % o.mounts.size()];
            if (m.remaining || distance > m.range) continue;
            a.weapon = m.id;
            a.ammo = m.kind == "torpedo" ? "TORP" : "HE";
            a.target_x = x;
            a.target_y = y;
            break;
        }
        return a;
    }
};
WARSHIP_MAIN(Bot)
