# Warship · 海战 AI 竞技场

每艘舰由一个独立的 C++17 进程操控。5v5 可通过占点取得 1000 分，也可直接全歼对方获胜。另有 2–16 人死斗。两种赛制均可选 DD、CA、BB、CVE、CV。双击[离线查看器](viewer.html)可观看完整的五舰混编队比赛，也可以载入自己的 JSON 回放。

## 跑第一场

需要 Python 3.9+ 和 g++ 或 clang++。在仓库根目录运行以下命令。

```sh
python warship/match.py team baseline --vs strong --map strait --seed 41
python warship/match.py ffa baseline --ships dd ca bb cve cv dd ca bb --map narrows --seed 17
```

工具会编译选手、给每舰启动一个独立实例，并打印胜者、得分与回放路径。默认回放为 `warship/replays/latest.json`，下一场完成后会覆盖。固定 `--seed` 可以重现确定性选手的炮弹散布和比赛结果。新赛制的 `play` 与 `ffa` 等价。复现第三版单挑请用 `duel-v3` 和当时的选手程序。

### 编队与部署

每队可以填一个程序名供五艘舰共用，也可以依次写五个不同程序。舰型允许重复。以下示例逐席为 A 队选择选手、为两队配置舰型，并加载[部署样例](deployment.json)。部署文件按 A 队五席、B 队五席排列。每项可填 `null` 使用该席默认位置，也可用整数米的 `x,y` 和可选的整数度数 `heading` 指定。坐标越界或船体重叠会在启动选手前报错。

```sh
python warship/match.py team weak baseline strong baseline strong --vs strong --ships-a dd dd ca bb cv --ships-b dd ca bb cve cv --deployment warship/deployment.json --seed 41
```

在查看器中点「打开回放」或把文件拖入页面。空格控制播放，左右方向键按记录帧前后跳转。镜头可跟随舰船或升空编队。「视野」可切换席位与全域观战。第四版默认每 10 刻和每个事件刻记录一帧，`--replay-every 1` 保存每刻；浏览器也能打开前三版回放。

编译器可以放在 PATH 中，也可以用 `CXX` 指定可执行文件。Windows 支持仓库根目录的 `tools/w64devkit/bin/g++.exe`。编译结果缓存在 `warship/build/`，修改源码、SDK 或编译参数会触发重编。

## 提交自己的 C++ 选手

复制 [template.cpp](template.cpp) 为 `player.cpp`。实现 `decide` 并保留末尾的 `WARSHIP_MAIN(Bot)`。每个选手在整局内使用同一进程，可以通过成员变量记录历史。SDK 负责按刻读取观察和刷新标准输出。[接口定义](warship.hpp)

```cpp
#include "warship.hpp"
struct Bot {
    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        a.throttle = 70;
        if (o.visible) {
            for (const auto& m : o.mounts) {
                if (m.kind == "torpedo" || m.remaining != 0) continue;
                a.weapon = m.id;
                a.ammo = "HE";
                a.target_x = o.enemy.x;
                a.target_y = o.enemy.y;
                break;
            }
        }
        return a;
    }
};
WARSHIP_MAIN(Bot)
```

- 可选的 `init(const warship::GameInfo& g)` 提供模式、席位、各舰所属队伍和舰型、指令延迟、搜索半径、隐蔽系数、部署区及点位。敌方自选出生点的坐标为 `(-1,-1)`。
- `o.self` 是本舰。`o.contacts[i]` 给出席位 i 的存活状态、击杀、队伍共享的当前可见性、最后目击时刻与舰船快照。首次发现前 `ship.seat == -1`。便捷字段 `o.enemy` 优先选最近的可见敌舰，失去视野后选择最近一次目击过的存活敌舰。
- `o.scores` 在组队赛按队、在死斗按席位索引。`o.points` 给出得分区的位置、半径、占领方与争夺状态。`o.throttle_target` 和 `o.rudder_target` 是本舰已生效的延迟指令。
- `o.mounts` 列出炮座、管数、射程和剩余装填刻数。`o.projectiles` 提供全场在途弹药的位置、速度、来源席位 `owner` 与相对本席的敌友标记 `friendly`。
- 坐标为整数米，速度为米/秒，角度为度，正 X 方向为 0°，正 Y 方向为 90°。`o.zone` 是安全正方形四边距原始地图边缘的米数。
- 动作包含节流阀、方向舵、至多一个开火武器编号、弹种与目标坐标。`weapon = -1` 表示保持火力。控制与开火指令会一起排队，延迟按舰型决定。

### 编写航母选手

`o.hangar` 是本席编队名册，含余弹 `ammo`、起降队列位置 `deck_position` 和操作 `deck_order`。`o.launch_cd` 是起飞与降落共享的剩余冷却刻数。`o.aircraft` 列出队伍视野内的空中编队，每组用 `(owner,id)` 标识。起飞指令使用舰型延迟，空中编队指令当刻生效。可在同一刻操舵、申请起飞并指挥一支编队。

```cpp
// decide() 中的一段示例。先放飞轰炸机，再给它航路或投放目标。
for (const auto& slot : o.hangar) {
    if (slot.kind == "bomber" && slot.state == "ready" && o.launch_cd == 0) {
        a.launch = slot.id;
        break;
    }
}
for (const auto& g : o.aircraft) {
    if (g.owner != o.self.seat || g.kind != "bomber" || !g.payload) continue;
    a.group = g.id;
    a.air_order = o.visible ? "ATTACK" : "MOVE";
    a.air_x = o.visible ? o.enemy.x : 30000;
    a.air_y = o.visible ? o.enemy.y : 30000;
    a.drop_distance = 1000;
    a.drop_heading = 0;
    break;
}
```

编队也接受 `RETURN` 返航或 `PILOT` 手动飞行。手动模式用 `air_throttle` 和 `air_rudder` 设节流阀与舵角。坐标和投放距离单位为米，方向单位为度。多人模式使用 `WARSHIP/4` 协议，旧版源码可用新 SDK 重编并检查多人假设。历史单挑入口保留了旧二进制协议。

程序参数可填内置名 `weak`、`baseline`、`strong`、`template`、`sparring`，也可写源码或已编译程序的路径。

```sh
python warship/build.py warship/player.cpp
python warship/match.py check warship/player.cpp --seed 7
python warship/benchmark.py --seed 17
python warship/match.py play warship/player.cpp baseline --ships bb ca --map atoll --replay warship/replays/atoll.json
python warship/match.py play template sparring --ships ca dd --map narrows --speed 4 --no-replay
python -m unittest discover -s warship -v
```

`check` 在组队和死斗中各让提交运行全部五种舰型，可用 `--opponent` 指定对手。程序故障时返回非零退出码。三档陪练参照 Boomerang 的做法，按可用决策能力分档。[弱陪练](weak.cpp)趋向最近的得分区并向当前坐标开火；[基准](baseline.cpp)把五席分到三个点，预判移动、控制交战距离并调度机群；[强陪练](strong.cpp)按共享态势分配点位、集中火力。`benchmark.py` 用三组换边对抗以及八席轮换死斗测试这三档程序。[实测与接口审查](REVIEW.md)

默认尽快推进模拟，`--speed 1` 对应实时，`--speed 4` 对应四倍速，均保留每秒 20 个游戏刻。

裁判运行本机可执行程序，适合可信的本地提交。每刻同时向存活席位发出观察，默认墙钟响应预算为 250 ms，第一步至少 3 s，可用 `--step-ms` 调整。退出、超时、超长响应或协议错误只淘汰故障席位，仍存活的选手继续比赛。标准输出只写协议。当前比赛工具丢弃选手的标准错误输出。

## 体素渲染

浏览器查看器使用预先导出的体素网格，双击即可离线观看。五种舰型共用 Boomerang 的体素人物积木，航母另有飞行甲板舰装。每个飞行编队按实际存活架数绘制。舰船脚底是水面锚点，画面会放大角色和弹药以便看清，命中范围由裁判的碰撞半径决定。

安装 Blender 后也可以用同一组模型、Boomerang 场景材质和灯光渲染静帧。`--camera map` 显示全图，`--camera 7` 跟随 7 号席位，`--view 7` 限制在该席的团队视野。

```sh
python warship/render.py warship/replays/latest.json --tick 600 -o warship/replays/frame.png
```

还可用 `--camera air:0:1` 跟随 A 席 1 号编队，选择该组已升空的刻。

现行战斗数值和裁决细节见[第四版规则](rules.md)。此前单挑的测试结果见[第三版平衡报告](BALANCE.md)。
