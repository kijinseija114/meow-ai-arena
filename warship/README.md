# Warship · 海战 AI 竞技场

两份 C++17 程序各自操控一名舰装角色，在 60 × 60 km 的海图上进行一局 1v1。两舰相距 50 km 开局，裁判每秒推进 20 刻。双击 [viewer.html](viewer.html) 即可观看第二版的内置对局，也可以载入自己的 JSON 回放。

## 跑第一场

需要 Python 3.9+ 和 g++ 或 clang++。在仓库根目录运行以下命令。

```sh
python warship/match.py play template baseline --ships dd ca --map strait --seed 7
```

工具会编译两个程序，打印获胜席位、比赛时长、裁决原因和回放路径。默认回放为 `warship/replays/latest.json`，下一场完成后会覆盖。固定 `--seed` 可以重现确定性选手的炮弹散布和比赛结果。

在查看器中点「打开回放」或把文件拖入页面。空格控制播放，左右方向键按记录帧前后跳转。「镜头」可选全图或跟随某一席，「景别」控制跟随距离。「视野」决定可以看见的对象，可用本舰视野与全域观战对照同一刻。首版回放使用文件中记录的原海图和舰位。新导出的 JSON 回放在版本 1 的文件格式中用 `rules_version=2` 标记本版规则。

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

- 可选的 `init(const warship::GameInfo& g)` 提供席位、地图大小、出生点、岛屿、双方舰型和刻频。
- `o.self` 是当前本舰。`o.visible` 表示当前能否看到对手。`o.enemy` 在丢失视野时停留在 `o.last_seen` 那一刻，首次发现前 `o.enemy.seat == -1`。
- `o.mounts` 列出本舰每座武器的编号、类型、管数、射程和剩余装填刻数。`o.projectiles` 给出场上每发弹药当前的位置和速度矢量。
- 坐标为整数米，速度为米/秒，角度为度，正 X 方向为 0°，正 Y 方向为 90°。`o.zone` 是安全正方形四边距原始地图边缘的米数。
- 动作包含节流阀、方向舵、至多一个开火武器编号、弹种与目标坐标。`weapon = -1` 表示保持火力。控制与开火指令会一起排队，延迟按舰型决定。

以下命令同样从仓库根目录运行。程序参数可写内置名 `template`、`sparring`、`baseline`，也可写源码或已编译程序的路径。

```sh
python warship/build.py warship/player.cpp
python warship/match.py check warship/player.cpp --seed 7
python warship/match.py play warship/player.cpp baseline --ships bb ca --map atoll --replay warship/replays/atoll.json
python warship/match.py play template sparring --ships ca dd --map narrows --speed 4 --no-replay
python -m unittest discover -s warship -v
```

`check` 会让提交程序轮流使用 DD、CA、BB，在三张地图上与[基准选手](baseline.cpp)各打一局。基准选手使用公开 SDK，根据当前视野和最后目击位置移动，避开岛屿和鱼雷，并结合指令延迟、武器装填和对手护甲选择开火动作。可用 `--opponent sparring` 更换对手。程序故障时命令返回非零退出码。

默认尽快推进模拟，`--speed 1` 对应实时，`--speed 4` 对应四倍速，均保留每秒 20 个游戏刻。

裁判运行本机可执行程序，适合可信的本地提交。每刻两席同时获得观察，默认墙钟响应预算为 250 ms，第一步至少 3 s，可用 `--step-ms` 调整。退出、超时、超长响应或协议错误判该席弃权，双方同时故障记双负。标准输出只写协议。当前比赛工具丢弃选手的标准错误输出。

## 体素渲染

浏览器查看器使用预先导出的体素网格，双击即可离线观看。驱逐舰、巡洋舰和战列舰共用 Boomerang 的体素人物积木，各自配置侧舷舰装。舰船脚底是水面锚点，画面会放大角色和弹药以便看清，命中范围由裁判的碰撞半径决定。

安装 Blender 后也可以用同一组模型、Boomerang 场景材质和灯光渲染静帧。默认镜头同时取景两舰，`--camera map` 显示全图，`--camera 0` 或 `1` 查看单舰。

```sh
python warship/render.py warship/replays/latest.json --tick 600 -o warship/replays/frame.png
```

战斗数值、落点分布、视野、缩圈与胜负判定见 [第二版规则](rules.md)。需求原文保存在 [rules](rules)。
