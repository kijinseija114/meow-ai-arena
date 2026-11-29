// 在本文件所在目录复制 template.cpp 为 player.cpp，然后运行：
//   python build.py player.cpp
//   python match.py ffa player.cpp weak --ships dd ca --seed 7
//   python match.py check player.cpp --seed 7
// 每席独占一个 Bot 实例。跨刻记忆可存为成员变量；stdout 由 SDK 写入。
#include "warship.hpp"
#include <algorithm>
#include <cmath>

struct Bot {
    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        // info() 在整局内有效；也可定义 void init(const warship::GameInfo&) 做开局准备。
        const int center = warship::info().size / 2;
        const auto& me = o.self;
        const int x = o.visible ? o.enemy.x : center;
        const int y = o.visible ? o.enemy.y : center;
        const double distance = std::hypot(x - me.x, y - me.y);
        const double bearing = std::atan2(y - me.y, x - me.x) * 180.0 / std::acos(-1.0);
        const double turn = std::remainder(bearing - me.heading, 360.0);
        a.throttle = distance > 3000 ? 85 : 0;
        a.rudder = std::clamp(static_cast<int>(turn * 2), -45, 45);
        // 起飞随舰令延迟生效，空中指令当刻生效。每刻只指挥一个本舰编队。
        if (!o.hangar.empty()) {
            for (const auto& group : o.hangar) {
                if (!o.launch_cd && group.state == "ready") { a.launch = group.id; break; }
            }
            int slot = o.tick % static_cast<int>(o.hangar.size());
            for (const auto& air : o.aircraft) {
                if (air.owner != me.seat || air.id != slot || air.state == "return") continue;
                a.group = slot;
                a.air_order = o.visible && air.payload ? "ATTACK" : "MOVE";
                a.air_x = x;
                a.air_y = y;
                a.drop_distance = 800;
                a.drop_heading = static_cast<int>(std::atan2(y-air.y, x-air.x)*180/std::acos(-1.0));
            }
        }
        if (!o.visible) return a;

        // 各座独立装填，每刻最多选一座；轮换起始编号让每座都有出手机会。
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
