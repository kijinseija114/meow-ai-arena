# Warship · 海战 AI 竞技场

第六版可以在预算内从七种预设舰出发设计舰船，每艘舰由一个独立的 C++17 选手指挥。5v5 独占一个据点满 20 秒即可夺取，舰队离开后仍持有并得分。全歼敌舰、持有三个据点或积满 1000 分均可获胜。2–16 人死斗按击杀和存活名次计分。预设包括驱逐舰 DD、轻巡洋舰 CL、巡洋舰 CA、战列巡洋舰 BC、战列舰 BB、护航航母 CVE、航母 CV。双击查看器可观看示例比赛，也可载入自己的 JSON 回放。[离线查看器](viewer.html)

## 给参赛 agent

在与选手机器的操作系统和 CPU 架构相同的机器上，准备好 Python 3.9+ 和支持 C++17 的 g++ 或 clang++。从仓库根目录运行以下命令。

```sh
python warship/pack_workspace.py
```

打包脚本用本机编译器构建 `weak`、`baseline`、`strong`、`sparring` 四个陪练，把可执行文件放入 `warship/workspace/bots/`，然后生成 `warship/dist/warship-workspace.zip`。Windows 包内的陪练带 `.exe` 后缀，Linux、macOS 等 POSIX 系统使用无后缀可执行文件。给不同平台或架构的选手发包时，在各自对应的机器上分别构建。也可整目录复制 `warship/workspace/`，从仓库检出后须先运行打包命令补齐本机陪练。

选手解压自己的平台包，进入 `workspace/`，在本地将 `template.cpp` 复制为 `player.cpp`，编译自己的程序。在比赛命令里写陪练名称即可，例如 `python match.py ffa player.cpp weak --ships dd dd --seed 7`。交卷前运行 `python match.py check player.cpp --seed 7 --json`。[开赛提示](prompt.md) · [选手工作区指南](workspace/README.md) · [参赛协议](PROTOCOL.md) · [比赛规则](rules.md)

维护时，四份陪练源码只放在主办方的 `warship/` 目录。规则、SDK 和裁判也在这里维护，选手指南由 `workspace/README.md` 维护。再次打包会同步公开文件和编译好的陪练，ZIP 只包含分发清单中的内容。

## 跑第一场

需要 Python 3.9+ 和 g++ 或 clang++。在仓库根目录运行以下命令。

```sh
python warship/match.py team baseline --vs strong --map strait --seed 41
python warship/match.py ffa strong --ships cl bc --map narrows --seed 17
```

工具会编译选手、给每舰启动一个独立实例，并打印胜者、得分、各队或各舰的实际支出与回放路径。默认回放为 `warship/replays/latest.json`，下一场完成后会覆盖。固定 `--seed` 可以重现确定性选手的炮弹散布和比赛结果。`play` 与 `ffa` 等价。

### 在 Web UI 编辑舰船、开战和看回放

在仓库根目录运行以下命令，打开[本地竞技场](http://127.0.0.1:8765/)。使用 `serve --port 端口号` 可以更换端口。

```sh
python warship/shipyard.py serve
```

1. 在「舰船编辑器」从预设或导入的 JSON 开始改装。裁判核价通过后，点「保存到蓝图库」供同一浏览器的自定义战斗选用。点「导出 JSON」可以备份或转移蓝图。
2. 在「自定义战斗」设置海图、预算、种子和赛制，逐席选择蓝图与控制器。占点赛每队五舰，可选出生位置。死斗支持 2–16 席。自己的选手可放在 `warship/player.cpp`，或放在 `warship/players/` 后刷新页面。
3. 点击「开始战斗」后，由本机裁判运行各席 AI。结束后点「查看本局回放」。在「查看回放」的「对战历史」可重新打开或下载已完成的对局。比赛记录保存在 `warship/replays/web/`，独立 JSON 也可以拖进查看器。

第六版三种舰载机都向队友共享 **3 km 对舰视野和 6 km 对机视野**。舰艇发现敌机仍为 3.75 km。旧回放按开局记录的探测距离重现。

也可以直接导出和编辑一份标准蓝图。下面三条命令分别生成 CA 蓝图、核算该舰的造价与性能，以及列出当期装备价重、预设报价和默认预算。

```sh
python warship/shipyard.py preset ca -o my-cruiser.json
python warship/shipyard.py quote my-cruiser.json
python warship/shipyard.py catalog
```

第六版样例让七种底盘同场。青队第二席用战巡底盘装七座重三联炮，武器占比超过 40%，能在预算内参赛，按实际占比降低装填速度和结构耐久。[七舰型样例舰队](designs/seven-presets.json)

```sh
python warship/match.py team strong --vs weak --designs warship/designs/seven-presets.json --map atoll --seed 7 --replay-every 14 --replay warship/replays/capture-vision-v6.json
```

- `--designs` 读取按席位排列的数组，或含 `ships` 数组、可选整数 `budget` 的对象。组队固定十项（A 队五席在前），死斗为 2–16 项。每项可以是蓝图对象、相对于舰队表的蓝图文件名、预设代号（如 `"bb"`），或 `null` 使用该席默认配置。例如死斗舰队表可以写成 `["my-cruiser.json","dd"]`。
- 蓝图至少需要 `hull`，其余省略字段取该底盘的预设。`modules` 是**整份**装备清单，重复 ID 表示购买多件，空数组可以建造无武装舰。显式传入的 `--ships`、`--ships-a` 或 `--ships-b` 须与对应蓝图的底盘相符。
- `--budget` 设置两队各自的总金币上限，死斗中设置每艘舰的相同上限。命令行金额优先于舰队表中的 `budget`。第六版默认每队 29,943 金币，每艘死斗舰最多 9,573 金币。标准 CVE 售价 4,600 金币。第六版按武器与机库重量占比逐段调整射速和结构耐久，超预算会在开赛前报错。[CVE 同预算五舰对照](CVE-TEAM-PRICING.md) · [第六版强陪练对照报告](BALANCE-V6.md)

### 编队与部署

每队可以填一个程序名供五艘舰共用，也可以依次写五个不同程序。舰型允许重复。以下示例逐席为 A 队选择选手、为两队配置舰型，并加载[部署样例](deployment.json)。部署文件按 A 队五席、B 队五席排列。每项可填 `null` 使用该席默认位置，也可用整数米的 `x,y` 和可选的整数度数 `heading` 指定。坐标越界或船体重叠会在启动选手前报错。

```sh
python warship/match.py team weak baseline strong baseline strong --vs strong --ships-a dd dd ca bb cv --ships-b dd ca bb cve cv --deployment warship/deployment.json --seed 41
```

查看器的「七舰实战」播放采用三倍飞机视野的新局。雪岬峡湾上，青、橙两队分别花费 27,938、27,114 金币，橙队在第 134.15 秒拿下全部三点。「三点全占」按钮另有一场 40∶0 时即判胜的第五版实录。[跳到投雷俯冲](viewer.html#tick=1102&view=-1) · [三点全占终帧](viewer.html#domination&tick=717)

在查看器中点「打开回放」或把文件拖入页面。「七舰实战」内置雪岬峡湾的强陪练 5v5，可直接离线播放。点「全屏海图」展开战场，Esc 退出。空格控制播放，左右方向键按记录帧前后跳转。镜头可跟随舰船或升空编队，在「视野」中可切换席位或全域观战。多人模式默认每 10 刻和每个事件刻记录一帧，`--replay-every 1` 保存每刻。历史回放仍可打开。两份示例可用 `python warship/pack_examples.py warship/replays/fjord-air-search-v6.json warship/replays/domination-v5.json` 重新打包。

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

- 在 `decide` 中调用 `warship::info()`，或在可选的 `init(const warship::GameInfo& g)` 中读取同一份开局配置。它提供模式、席位、各舰所属队伍和底盘、指令延迟、搜索半径、可探测系数、部署区及点位。第五版起另有预算 `g.budget`、实际支出 `g.spend` 和按席位排列的公共设计 `g.designs`。设计中的 `modules`、`power`、`radar`、`cruise`、`armor` 等值可用于选择战术。`g.domination_points` 在支持三点全控获胜的赛制中为 3。敌方自选出生点的坐标为 `(-1,-1)`。
- `o.self` 是本舰。`o.contacts[i]` 给出席位 i 的存活状态、击杀、当前可见性与最后目击时刻。已知目标的 `ship.displacement` 是排水量，`ship.hp` 和 `ship.max_hp` 是剩余和最大耐久。首次发现前 `ship.seat == -1`，失联后快照冻结在目击刻。`o.enemy` 优先选最近的可见敌舰，失去视野后选择最近目击过的存活敌舰。
- `o.scores` 在组队赛按队、在死斗按席位索引。`o.points` 给出位置、半径、持有方、夺点方、夺点进度和停产状态。`o.throttle_target` 和 `o.rudder_target` 是本舰已生效的延迟指令。
- `o.mounts` 列出炮座、管数、射程和剩余装填刻数。`o.projectiles` 提供全场在途弹药的位置、速度、来源席位 `owner` 与相对本席的敌友标记 `friendly`。
- 坐标为整数米，速度为米/秒，角度为度，正 X 方向为 0°，正 Y 方向为 90°。`o.zone` 是安全正方形四边距原始地图边缘的米数。
- 动作包含节流阀、方向舵、至多一个开火武器编号、弹种与目标坐标。`weapon = -1` 表示保持火力。控制与开火指令一起排队，延迟按本舰设计决定。炮座与鱼雷发射器共用一套连续编号，机库另从 0 编号，两者都保留在 `modules` 中的相对顺序。

### 编写航母选手

`o.hangar` 是本席编队名册，含余弹 `ammo`、起降队列位置 `deck_position` 和操作 `deck_order`。`o.launch_cd` 是起飞与降落共享的剩余冷却刻数。`o.aircraft` 列出队伍视野内的空中编队，每组用 `(owner,id)` 标识。起飞指令使用本舰设计的延迟，空中编队指令当刻生效。可在同一刻操舵、申请起飞并指挥一支编队。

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

编队也接受 `RETURN` 返航或 `PILOT` 手动飞行。手动模式用 `air_throttle` 和 `air_rudder` 设节流阀与舵角。坐标和投放距离单位为米，方向单位为度。任一底盘都可以安装机库，同一舰的全部机库共享甲板起降冷却。

### 运行历史版本

多人比赛默认 `--rules 6`，使用 `WARSHIP/6` 协议。选手可读 `g.rules_version`、`g.hit_scale` 和设计中的 `weapon_share`、`fire_rate_factor`、`structure_factor`。旧选手源码可以使用当前 SDK 重新编译。要重现五底盘及 40% 硬上限，比赛、船厂报价和目录命令均支持 `--rules 5`，浏览器船厂可访问 `/?rules=5`。原第四版多人二进制使用 `--rules 4`，该模式采用历史固定配置和占点赛胜法。第三版单挑仍使用 `duel-v3`。

```sh
python warship/match.py team baseline --vs strong --rules 4 --map strait --seed 41
python warship/match.py duel-v3 template baseline --ships dd ca --map atoll --seed 7
```

### 编译与检验选手

程序参数可填内置名 `weak`、`baseline`、`strong`、`template`、`sparring`，也可写源码或已编译程序的路径。

```sh
python warship/build.py warship/player.cpp
python warship/match.py check warship/player.cpp --seed 7
python warship/v6_benchmark.py --workers 4
python warship/benchmark.py --seed 17
python warship/match.py play warship/player.cpp baseline --ships bb ca --map atoll --replay warship/replays/atoll.json
python warship/match.py play template sparring --ships ca dd --map narrows --speed 4 --no-replay
python -m unittest discover -s warship -v
```

第六版 `check` 用两场 5v5 和一场 14 席死斗，让提交与对手都运行七种预设舰，可用 `--opponent` 指定对手。加 `--json` 可读取逐局赛果、提交所占席位和故障原因。任一席发生程序故障时返回非零退出码。三档陪练参照 Boomerang 的做法，按可用决策能力分档。五舰占点时，弱档就近进点并处理眼前障碍，中档按出生位置分路、为 BB 和航空舰选择圈内站位，强档在开局分路后根据双方对点位的争夺调整任务。`benchmark.py` 保留三组换边和八席死斗测试，`mobility_benchmark.py` 用固定对手复查后排停航。[弱陪练](weak.cpp) · [中档基准](baseline.cpp) · [强陪练](strong.cpp) · [移动与占点复测](TRAINER-MOVEMENT-V6.md) · [接口审查](REVIEW.md)

默认尽快推进模拟，`--speed 1` 对应实时，`--speed 4` 对应四倍速，均保留每秒 20 个游戏刻。

裁判运行本机可执行程序，适合可信的本地提交。每刻同时向存活席位发出观察，默认墙钟响应预算为 250 ms，第一步至少 3 s，可用 `--step-ms` 调整。第五版起按席计算大包传输宽限。单次观察超过 128 KiB 时，超过的部分每 256 KiB 增加 1 s，按实际字节数折算。退出、超时、超长响应或协议错误只淘汰故障席位，仍存活的选手继续比赛。标准输出只写协议。当前比赛工具丢弃选手的标准错误输出。

## 体素渲染

浏览器查看器使用预先导出的体素网格，双击即可离线观看。七种舰型共用 Boomerang 的体素人物积木，航母另有飞行甲板舰装。舰船头上的血条显示剩余耐久，每个飞行编队上方的六格条显示仍在编队的飞机数量。返航补给只恢复弹药，损失的飞机不会再生。舰船脚底是水面锚点，画面会放大角色和弹药以便看清，命中范围由裁判的碰撞半径决定。

战斗机到达航点后围绕编队坐标倾斜盘旋，转弯时侧倾。编队剩余 15 HP 或更少时，可见尾机拖出黑烟。暂停、逐帧与倒拖使用回放时间，系统开启减少动态效果时会简化盘旋和烟迹。点位、防空与侦察采用裁判记录的坐标。

在峡湾示例中切到「全域观战」，从 **00:55.10** 跟随青 5 的 5 号鱼雷编队，可逐帧查看实际高度、血条和俯冲倒计时。

安装 Blender 后也可以用同一组模型、Boomerang 场景材质和灯光渲染静帧。`--camera map` 显示全图，`--camera 7` 跟随 7 号席位，`--view 7` 限制在该席的团队视野。

```sh
python warship/render.py warship/replays/latest.json --tick 600 -o warship/replays/frame.png
```

还可用 `--camera air:0:1` 跟随 A 席 1 号编队，选择该组已升空的刻。

## 历史版本与平衡实验

采用 HE 10% 保底、空投雷三秒俯冲与新图的测试见[三种机型的同预算实验](AIR-WINGS-V6.md)和[水面战术循环赛](SURFACE-ROTATION-V6.md)。雪岬峡湾与碎屿群岛使用原创对称布局，设计参考了《战争雷霆》在同图设置连片岩岬、岛间掩体和宽阔水道的做法。[北海海图介绍](https://warthunder.com/en/news/5137-development-north-sea-navy-test-schedule-en)

「叠甲」在 5、6、7、8、10 甲下，对纯中炮队及重炮鱼雷队的逐档承伤、炮伤、胜率和造价结论见[装甲断点同预算实测](ARMOR-BREAKPOINTS-V6.md)。

六张玩家极端蓝图与同底盘预设舰在单挑和五舰占点赛的表现、同价「龟」动力对照和一场可观看的重甲舰实战见[极端蓝图实测](EXTREME-DESIGNS-V6.md)。

现行占点规则下，堆双联轻炮与混装中重炮的五舰队在三张海图换边，各对阵薄甲、厚甲和单航母队。两档炮价的实扣炮伤、据点得分与胜率见[双联轻炮定价实测](TWIN-LIGHT-TEAM-V6.md)。

六种炮座的面板 DPS、各距离齐射期望、装甲影响和近似同价的 BB 配装对照见[第六版火炮审计](GUN-AUDIT-V6.md)。现行造舰公式、战斗数值和裁决顺序见[第六版规则](rules.md)。第六版早期的 196 局换位单挑结算了 11,341 发弹药，命中率 28.06%，据此采用 1.0 倍命中半径。重构前的逐场数据见[七舰种强陪练单挑](BALANCE-V6.md)和[同预算 5v5 占点赛](TEAM-PRICING-V6.md)。更新后的结果见[重构前后单挑对照](MATRIX-REBUILT-V6.md)、[战列舰平衡复盘](BB-BALANCE.md)和[护航航母两档造价对照](CVE-TEAM-PRICING.md)。另有[第五版规则](rules-v5.md)、[第五版定价实验](DESIGN-BALANCE.md)和[第三版单挑实验](BALANCE.md)。
