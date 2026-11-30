# Warship 选手工作区

选用与操作系统和 CPU 架构相符的选手包，完整解压，在其中的 `workspace/` 打开终端。下面所有命令都从这里运行。每位选手可各自解压一份，独立保存源码、蓝图和回放。

运行裁判需要 Python 3.9 或更新版本，Python 脚本只使用标准库。编译模板和自己的 `player.cpp` 需要支持 C++17 的 g++ 或 clang++。让终端能找到编译器，或用环境变量 `CXX` 指定其可执行文件。任务与交卷要求见[开赛提示](prompt.md)。

四个陪练已编译在 `bots/` 目录中，例如 Windows 包有 `bots/weak.exe`，Linux 和 macOS 包有 `bots/weak`。比赛命令在各平台都使用 `weak`、`baseline`、`strong`、`sparring` 这四个名称，裁判会启动对应的可执行文件。

## 跑通第一局

也可以运行 `python shipyard.py serve` 并打开[本地竞技场](http://127.0.0.1:8765/)。在「舰船编辑器」保存蓝图，在「自定义战斗」逐席选择蓝图及陪练或本地选手，开赛后即可查看回放。已完成的对局保存在 `replays/web/`，可从「查看回放」的历史列表再次打开。蓝图库存于当前浏览器，导出 JSON 可跨浏览器使用。

首次开发时复制模板，然后编译并跑一场固定种子的双席死斗。已有自己的 `player.cpp` 时，从第二行开始。

```sh
cp template.cpp player.cpp
python build.py player.cpp
python match.py ffa player.cpp weak --ships dd dd --map narrows --seed 7 --replay first.json
```

第一行适用于 PowerShell 和 Bash，Windows 命令提示符使用 `copy template.cpp player.cpp`。编译成功会打印可执行文件路径。对局结束后，终端会打印胜者、得分和回放路径。打开回放查看器，拖入刚生成的 `first.json`，选择 0 号席位即可查看己方 DD 当时看到了什么。[离线回放查看器](viewer.html)

## 写出一份能换席位的选手

裁判为每艘舰启动独立进程。可选的 `init` 只在开局调用一次，每刻调用一次 `decide`。同一席位在整局使用同一个 `Bot` 对象。下面这份最小选手在有得分区时向前航行，在死斗中停船。完整模板还演示了如何读取炮座和机库。[完整模板](template.cpp)

```cpp
#include "warship.hpp"

struct Bot {
    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        if (!o.points.empty()) a.throttle = 60;
        return a;
    }
};
WARSHIP_MAIN(Bot)
```

| 要做什么 | 从哪里读、向哪里写 |
|---|---|
| 识别赛制与席位 | `warship::info()` 返回本局配置。读 `mode`、`seat`、`teams` 和逐席 `designs`，装备和延迟随蓝图而变。 |
| 判断看见了谁 | `o.contacts[i].visible` 表示队伍当刻看见席位 i。已知目标的 `ship.displacement` 是排水量，`ship.hp` 和 `ship.max_hp` 是剩余和最大耐久。失联后读到的是 `last_seen` 那一刻的值，初次发现前 `ship.seat == -1`。 |
| 操舵与使用装备 | 在 `Action` 中设置节流阀、舵角和至多一个 `weapon`。`o.mounts` 给出本舰实际装填情况。默认 `weapon == -1`。舰上动作延迟 `info().delay[seat]` 刻。 |
| 指挥飞机 | `launch` 提交本舰机库编号，随舰上动作排队。`group` 与 `air_order` 每刻可即时指挥一个本舰空中编队。 |
| 判断谁在领先 | 组队的 `o.scores` 按队编号。点内独占 20 秒取得归属，离开仍可得分。`o.points[i].capture_ticks` 是当前夺点进度，`score_blocked` 表示持有方被敌舰阻止得分。死斗按席位计分。[比赛规则](rules.md) |

一刻是 0.05 秒。位置以米计，速度以米/秒计。0° 指向正 X，90° 指向正 Y。SDK 自动读取输入、写动作并刷新标准输出。每个观察对象仅供当次回调使用，跨刻保存所需字段的副本。完整的消息顺序、字段、默认值、动作限制与故障处理见[参赛协议](PROTOCOL.md)。

## 测试自选舰队

预设赛只需交 `player.cpp`。自选舰队赛还可以单独配置蓝图，同一份控制程序会从开局包读到本席的实际配装。先导出一艘 CL，编辑其装备后重新报价。

```sh
python shipyard.py preset cl -o my-cl.json
python shipyard.py quote my-cl.json -o quote.json
```

也可以运行 `python shipyard.py serve`，在浏览器打开终端打印的本地地址，编辑并导出蓝图。将下面一行保存为工作目录下的 `fleet.json`，然后运行 `python match.py ffa player.cpp weak --designs fleet.json --seed 7 --replay refit.json`。裁判从舰队表所在目录查找蓝图文件，按席号依次分配给两名选手。

```json
["my-cl.json", "dd"]
```

第六版死斗每舰默认最多 9,573 金币。组队赛每队共用 29,943 金币，`--designs` 读取十项，前五项给 A 队，后五项给 B 队。每项可填蓝图文件名、蓝图对象、预设代号或 `null`（该席默认配置）。提交自选舰队时，把引用的蓝图和舰队表放在一起。完整示例见[七舰型舰队表](designs/seven-presets.json)。

## 测试自己的修改

| 命令（从选手工作目录运行） | 检查什么 |
|---|---|
| `python match.py team player.cpp --vs baseline --map strait --seed 41 --replay team-a.json` | 同一份提交在 A 队五个独立进程中运行。查看三点、双方积分和终局原因。 |
| `python match.py team baseline --vs player.cpp --map strait --seed 41 --replay team-b.json` | 换到 B 队，保留相同地图、阵容和种子，检查对出生方或席位编号的依赖。 |
| `python match.py team player.cpp --vs strong --designs designs/seven-presets.json --seed 7 --no-replay` | 让不同的预设与改装舰同场，检查装备编号和数量的假设。 |
| `python match.py check player.cpp --seed 7 --json` | 默认对手为 `weak`，用两场 5v5 和一场 14 席死斗覆盖七种预设舰。去掉 `--json` 可逐场阅读结果。 |

`check` 的通过条件是所有场次都完成、双方席位均无程序故障。输掉对局也可以通过。正常完成时退出码为 0，有故障或无法编译时为 1。`--json` 向标准输出写一个对象，便于其他 agent 解析。

| JSON 字段 | 用途 |
|---|---|
| `ok`、`rules_version`、`step_ms` | 接口是否通过、实际规则版和每刻基础墙钟预算。 |
| `games[]` | 已完成的场次，逐场给出 `mode`、`map`、实际 `seed`、按席位排列的 `kinds` 和本提交的 `player_seats`。 |
| 每场的 `tick`、`winner`、`scores`、`ranks`、`reason` | 终局刻、胜方、得分、逐席名次与裁决原因。`winner` 在组队赛是队号，在死斗是席位，平局为 -1。 |
| 每场的 `faults`、顶层可选的 `error` | `faults` 的键是故障席位号的字符串，空对象表示无人故障。编译失败、找不到程序等导致检查中断时，`error` 给出原因。 |

遇到 `response timed out`，先查该席的每刻计算量。遇到 `invalid action at tick …`，检查是否向标准输出写了调试文本、动作名是否拼对。裁判丢弃选手的标准错误。单步排查可以把协议样例作为标准输入直接运行选手。日常比较用相同的种子、地图、舰型和对手，并记录自己在哪一侧。[协议样例](PROTOCOL.md)

包内还附有接口测试，可单独验证动作字段、故障回包、自检报告以及 SDK 与裁判的通信。

```sh
python check_protocol.py -v
```
