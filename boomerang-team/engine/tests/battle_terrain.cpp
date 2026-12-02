// From the repository root, compile with g++ -std=c++17 and run the resulting executable.
#include "../../workspace/dart.hpp"
#include <cassert>
#include <fstream>
#include <iterator>

using namespace dart;

static Game open_game(const char* name) {
    std::ifstream file(std::string("boomerang-team/workspace/maps/") + name + ".txt");
    assert(file);
    auto map = std::make_shared<Map>();
    const std::string source{std::istreambuf_iterator<char>(file), {}};
    assert(parse_map(source, *map).empty());
    Map copy;
    assert(parse_map(map_file_text(*map), copy).empty());
    assert(terrain_lines(copy) == terrain_lines(*map));
    Config cfg;
    cfg.select_mode(M_ELIM);
    cfg.spawn_jit = 0;
    cfg.col_start = 2000;
    Game game(cfg, map, true);
    for (int k = 0; k < game.n; ++k) {
        game.p[k].x = 2000 + 1000*k;
        game.p[k].y = 1500;
    }
    return game;
}

static void test_mud() {
    auto game = open_game("meadow");
    assert(game.M().mud.size() == 1);
    const auto z = game.M().mud[0];
    auto& p = game.p[0];
    p.x = z.x1;
    p.y = (z.y0 + z.y1)/2;
    Action actions[MAXP]{};
    actions[0].mx = 1000;
    const auto v = game.cf.run_v;
    game.step(actions);
    assert(p.vx == v*2/5 && p.x > z.x1);
    for (int i = 0; i < 4*TICKS; ++i) {
        game.step(actions);
        assert(p.vx == v*2/5);
    }
    game.step(actions);
    assert(p.vx == v);
    p.x = z.x0;
    p.st = S_DASH;
    p.timer = game.cf.dash_t + game.cf.dash_post;
    p.ax = UNIT;
    assert(p.muddy_steps == 0);
    game.step(actions);
    assert(p.x == z.x0 + game.cf.dash_v*2/5);
}

static void test_snow_paths() {
    for (size_t id = 0; id < 4; ++id) {
        auto game = open_game("snowpass");
        const auto& s = game.M().snowballs.at(id);
        const auto& b = game.snowballs.at(id);
        Action actions[MAXP]{};
        for (int step = 0; step < 10; ++step) game.step(actions);
        assert(b.state == SNOW_READY && b.x == s.x && b.y == s.y);
        game.p[0].x = s.x + s.r + game.cf.body_r - 1;
        game.p[0].y = s.y;
        game.step(actions);
        assert(b.state == SNOW_ROLLING && b.by == 0);
        const i64 initial_speed = b.speed;
        // 在下游放一位队友和一位对手。
        for (int k : {1, 5}) {
            game.p[k].x = s.x - (k == 1 ? 6500 : 9000);
            game.p[k].y = s.lane_y;
        }
        while (game.t < 180 && b.y != s.lane_y) {
            const i64 last_x = b.x;
            game.step(actions);
            assert(b.x < last_x && b.state == SNOW_ROLLING);
        }
        assert(b.y == s.lane_y && b.speed > initial_speed);
        while (game.t < 240 && b.state == SNOW_ROLLING) game.step(actions);
        assert(b.state == SNOW_GONE);
        assert(game.p[0].alive);
        for (int k : {1, 5}) {
            assert(!game.p[k].alive && game.p[k].cause == K_SNOWBALL && game.p[k].killer == 0);
        }
    }
}

static void test_dart_and_chain() {
    auto game = open_game("snowpass");
    const auto& s = game.M().snowballs[0];
    auto& d = game.d[0];
    d.st = D_OUT;
    d.x = s.x + s.r + game.cf.dart_r + 5;
    d.y = s.y;
    d.vx = -UNIT;
    d.left = 5000;
    Action actions[MAXP]{};
    game.step(actions);
    assert(game.snowballs[0].state == SNOW_ROLLING && game.snowballs[0].by == 0);
    // 把第二颗球摆到第一颗球的滚动轨迹上。镖收回，以便单独验证球与球的触碰。
    d.st = D_HAND;
    auto& next = game.snowballs[1];
    next.x = s.x - 1300;
    next.y = s.y + (s.lane_y > s.y ? 500 : -500);
    for (int i = 0; i < 20 && next.state == SNOW_READY; ++i) game.step(actions);
    assert(next.state == SNOW_ROLLING && next.by == 0);
}

static void test_bot_protocol() {
    auto game = open_game("snowpass");
    auto info = game.info_for(0, 10, 1000);
    std::istringstream header(protocol_header(info));
    GameInfo decoded;
    assert(read_info(header, decoded));
    assert(terrain_lines(decoded.M()) == terrain_lines(game.M()));
    bool subscribed = false;
    assert(parse_bot_reply("0 0 0 0 0 0", game.cf, true, subscribed).ok && !subscribed);
    assert(!parse_bot_reply("0 0 0 0 0 0 TERRAIN", game.cf, false, subscribed).ok && !subscribed);
    const Obs initial = game.observe(0);
    std::istringstream plain(protocol_step(initial));
    Obs ob;
    assert(read_obs(plain, decoded, ob));
    assert(ob.snowballs.size() == 4 && ob.snowballs[0].state == SNOW_READY);
    assert(parse_bot_reply("0 0 0 0 0 0 TERRAIN\r", game.cf, true, subscribed).ok && subscribed);
    game.p[0].x = game.snowballs[0].x + game.M().snowballs[0].r + game.cf.body_r - 1;
    game.p[0].y = game.snowballs[0].y;
    Action actions[MAXP]{};
    for (int k = 0; k <= game.cf.delay; ++k) game.step(actions);
    const Obs rolling = game.observe(0);
    assert(rolling.snowballs[0].state == SNOW_ROLLING);
    std::istringstream extended(protocol_step(rolling, subscribed));
    assert(read_obs(extended, decoded, ob));
    assert(ob.snowballs[0].by == 0 && ob.snowballs[0].x == rolling.snowballs[0].x);
    Game predicted(decoded, ob);
    assert(predicted.snowballs[0].state == SNOW_ROLLING);
}

int main() {
    test_mud();
    test_snow_paths();
    test_dart_and_chain();
    test_bot_protocol();
}
