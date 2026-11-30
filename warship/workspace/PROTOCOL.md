# Warship 第六版选手接口

每个存活席位每刻收到一份观察，返回一条动作。参加 `match.py team` 或 `match.py ffa` 时，默认使用下述 `WARSHIP/6`。C++17 选手可直接使用 SDK。自行读写标准输入输出的程序可按本文的字段顺序接入。[C++ 头文件](warship.hpp) · [可编译的模板](template.cpp) · [游戏规则](rules.md)

## C++ 调用约定

```cpp
#include "warship.hpp"

struct Bot {
    warship::Action decide(const warship::Obs&) {
        warship::Action a;
        a.throttle = 50;
        return a;
    }
};
WARSHIP_MAIN(Bot)
```

SDK 为每局每席构造一个 `Bot`。可选的 `void init(const warship::GameInfo& g)` 在首刻前调用一次，之后每刻调用 `decide`。成员变量可跨刻保留。用 `warship::info()` 可以在两个回调中取得同一份 `const GameInfo&`。当前 `Obs` 只在本次回调期间有效。SDK 自动填入刻号、读写协议和刷新输出。

| 决策时需要的信息 | 从哪里取 |
|---|---|
| 本席与各方身份、初始设计 | `g.seat`、`g.teams[i]`、`g.kinds[i]`、`g.designs[i]`、`g.friendly(i)`，下标 `i` 是全场席号 |
| 本舰与敌方最后位置 | `o.self`，以及 `o.contacts[i]` 的 `alive`、`visible`、`last_seen`、`ship`。从未目击时 `ship.seat == -1`，失联后 `ship` 保留最后一次快照 |
| 快捷目标 | `o.enemy` 优先选当前可见的最近存活敌舰，其次选最后目击时刻最新的存活敌舰。用 `o.visible` 区分两种情况，`o.enemy.seat == -1` 表示没有已知目标 |
| 目标排水量与剩余耐久 | `o.contacts[i].ship.displacement` 是该舰的造舰排水量。`ship.hp`、`ship.max_hp` 是观察到的剩余和最大耐久，失联后保持最后目击值。`o.enemy` 可读相同字段 |
| 据点与分数 | `o.points[i]` 提供持有方、夺点方、进度、争夺与停产状态。`o.scores` 在组队赛按队号、死斗按席号索引 |
| 本舰控制与装备 | `o.throttle_target`、`o.rudder_target` 是已生效的目标值，`o.self.throttle`、`o.self.rudder` 是实际值。`o.mounts` 给出本舰水面武器，`o.hangar`、`o.launch_cd` 给出本舰机库和甲板状态 |
| 空中与水面的其他实体 | `o.aircraft` 为己方视野内的编队，`o.projectiles` 为全场在途弹药，两者均可读 `owner` 和 `friendly`。只有 `owner == g.seat` 的编队接受本席指令 |

## 进程和时限

裁判向 stdin 发 ASCII 文本，以空白分隔字段、换行分隔包。开局先发一行 `WARSHIP/6`，紧接第 0 刻的一行 `F`。每刻读完观察后回一行动作。组队赛可协商额外的据点观察 `P`，当前 SDK 自动处理。沉没席位停止接收观察，终局由裁判关闭进程。所有席位同时作决定，即使共用同一可执行文件，也各有自己的进程和临时工作目录。

stdout 只用于动作，每行须以换行结束并立即刷新，整行含换行最多 512 字节。裁判丢弃 stderr。默认每刻限时 250 ms，第 0 刻至少 3 秒，可用 `--step-ms` 调整。读写管道和解析都占用本席时限。单刻输入（含首刻的开局行）超过 128 KiB 的部分，按每 256 KiB 增加 1 秒折算宽限。超时、退出、错误刻号或非法行会使本席弃权。回放中的 `result.faults` 记录故障席号和原因。[本地裁判](match.py)

## 开局行 `WARSHIP/6`

下面的换行只表示分组，实际开局包**只有一行**。记号 `n [ROW] × n` 表示先读一个数量，再按顺序读该数量的记录。`N` 是席位数，席号从 0 开始。坐标和半径为米，速度为米/秒，角度为度（+X 为 0°，+Y 为 90°），时间字段除另注外均为模拟刻。

```text
WARSHIP/6 seat mode hz max_ticks size map air_detection capture_goal point_award stalemate_ticks N
[kind team search signature delay spawn_x spawn_y spawn_heading] × N
n_islands [x y radius] × n_islands
n_boxes [team x0 y0 x1 y1] × n_boxes
n_points [id x y radius] × n_points
domination_points budget n_spend [spend] × n_spend hit_scale
[DESIGN] × N
```

- `mode` 为 `team` 或 `ffa`。海图是边长 `size` 的正方形。组队赛的 `max_ticks` 是理论上界，僵局看距上次得分的刻数。死斗按 `max_ticks` 结算。
- `g.map` 可读海图名。除 `strait`、`atoll`、`narrows` 外，还可用 `fjord`（雪岬峡湾）、`skerries`（碎屿群岛）、`coral`（珊瑚浅滩）、`sound`（巨门海峡）。`g.islands` 给出当前赛制下全部实体岛礁的圆心与半径，礁盘与悬崖均会阻挡舰体、鱼雷和水面视线。回放的 `map.scenery` 记录边界外的港口、海岸与远岛，只供绘制。
- 每席记录按席号排列，分别对应 SDK 的 `g.kinds`、`teams`、`detection`、`signature`、`delay`、`spawns`。其中 `search` 是本舰水面搜索半径，乘目标 `signature` 得该舰的实际发现距离。`g.air_detection` 是飞机发现敌舰的半径（3,000 米），`g.ship_air_detection` 和 `g.plane_air_detection` 是舰艇和飞机发现敌机的半径（3,750 米、6,000 米）。组队赛的敌舰出生信息为 `-1 -1 0`。死斗的圆周出生点全部公开。
- `n_boxes` 与 `n_points` 在死斗中均为 0。组队赛中 `spend` 为各队总支出，死斗为各席支出。预算、造价与支出按 64 位有符号整数读取。

每项 `DESIGN` 如下。SDK 将 `name_hex` 解码到 `g.designs[i].name`，按 `n_modules` 读取装备到 `modules`，其余数值可按表中同名成员读取。

```text
name_hex price mass weapon_mass hp armor cruise throttle_rate rudder_rate drive inertia turn_rate
gun_range torpedo_range hangars power integration radar control compartments
n_modules [module_id] × n_modules weapon_share fire_rate_factor structure_factor
```

舰名取 UTF-8 字节的十六进制表示，例如 `4341` 为 `CA`，协议用 `-` 表示空字串。装备 ID 是单独的 ASCII 字段，可重复。两项 `*_range` 分别取本舰各类炮座或鱼雷发射器的最大射程，没有该类装备时为 0。`mass` 是造价所用排水量，`inertia` 是舰体运动所用的惯性质量。

## 每刻观察行 `F`

```text
F tick zone throttle_target rudder_target N
[alive kills visible last_seen known (SHIP 当且仅当 known=1)] × N
n_scores [score] × n_scores
n_points [id x y radius owner contested] × n_points
n_mounts [id kind barrels range reload remaining] × n_mounts
n_projectiles [id owner kind ammo x y z vx vy vz friendly] × n_projectiles
launch_cd n_hangar [id kind hp count state ammo deck_position deck_order] × n_hangar
n_aircraft [id owner kind x y z vx vy heading hp count state payload throttle rudder ammo] × n_aircraft
```

`SHIP` 是下面的 13 个字段。队号由开局的席号表查得。布尔值在行内均为 `0` 或 `1`，耐久、方向、速度和分数允许小数。

```text
seat kind x y vx vy heading throttle rudder hp max_hp armor radius
```

- `zone` 为安全正方形距各图边的距离，两轴安全范围都是闭区间 `[zone, size-zone]`。组队赛为 0。首刻 `tick=0`。
- 接触记录依次对应所有席位，包括自己。`alive` 和 `kills` 始终公开。未见过的敌舰为 `visible=0, last_seen=-1, known=0`，该条至此结束。失联后为 `visible=0, known=1`，后面仍有整条旧快照。组队的友舰共享实时状态。
- 点位 `owner` 为持有队号，中立为 `-1`。据点完成夺取后，持有方离圈仍保有归属。`contested` 表示双方同时在圈。SDK 用已知席号从 `g.designs[seat].mass` 填充舰船快照的 `displacement`。
- 武器 `kind` 为 `small/medium/heavy/torpedo`。每座独立装填，`reload` 是实装后的总刻数，`remaining` 为当前剩余刻数。
- 弹药 `kind` 还可能为 `bomb`。机库和编队的 `kind` 使用 `fighter/bomber/torpedo`，两艘不同的舰上可以有相同的机库号，须用 `(owner,id)` 识别编队。
- 机库 `state` 为 `ready/airborne/lost`。队列从 0 计数，`deck_order` 为 `launch/land`，未排队为 `-1 none`。空中编队 `state` 为 `hold/move/attack/dive/return/pilot`。`ammo` 为战斗机剩余开火秒数或攻击机余下的载荷数，`payload` 表示是否仍携带可投放载荷。SDK 根据所属队伍计算飞机的 `friendly`。

### 据点进度行 `P`（第六版组队赛）

裁判对子进程设置环境变量 `WARSHIP_POINT_PROGRESS=1` 时，选手可在第 0 刻的动作前单独输出并刷新一行 `POINTS/1`。裁判随即发送第 0 刻的 `P` 行，以后每刻紧跟在 `F` 行后发送。直接提交动作的旧选手继续只收 `F`。使用当前 C++ SDK 的选手直接读取 `o.points`。

```text
P n_points [capturing_team capture_ticks capture_required score_blocked] × n_points
```

各点顺序与 `F` 一致。`capturing_team` 为推进方，空闲时为 `-1`。`capture_ticks` 为已积累的独占刻数，争夺时冻结，归属变更时清零。`capture_required` 为 400。`score_blocked` 表示已有归属的点因敌舰在圈而停止产分，即便只有进攻方在圈也会置为 1。回放公开同名字段，易手刻另有 `capture` 事件。

## 选手回包

每刻可以用 7 个字段提交水面动作，或用 16 个字段同时提交水面和航空动作。第一项必须是输入中相同的 `tick`。弹种和命令枚举均区分大小写，其余动作数值必须是十进制整数，绝对值至多为 2,147,483,647。

```text
tick throttle rudder weapon ammo target_x target_y
tick throttle rudder weapon ammo target_x target_y launch group air_order air_x air_y drop_distance drop_heading air_throttle air_rudder
```

| 字段 | 执行效果 |
|---|---|
| `throttle rudder` | 目标节流阀限制到 −100～100，目标舵角限制到 −45～45。这两个值每刻都重新提交 |
| `weapon ammo target_x target_y` | `-1` 保持火力。否则以本舰武器编号向图内坐标开火，炮座用 `HE/AP`，鱼雷用 `TORP`。即使不开火，也要填一种合法弹种 |
| `launch` | 本舰机库编号，`-1` 跳过。起飞、操舵和水面开火指令经过 `g.delay[g.seat]` 刻后执行 |
| `group air_order` | 对本舰一支空中编队立即下令。`group=-1` 或 `NONE` 沿用现有任务。`MOVE` 飞向图内的 `air_x air_y`，`RETURN` 返航，`PILOT` 使用最后两个字段手动飞行，取值范围与舰舵相同 |
| `ATTACK` 的参数 | `air_x air_y` 是投放目标，`drop_distance` 是由目标沿 `drop_heading` 反方向退回的距离。轰炸机为 0–3,000 m，鱼雷机为 0–40,000 m。起点和目标都须在图内，朝向按 360° 取模 |

短回包省略的航空部分等效于 `-1 -1 NONE 0 0 0 0 0 0`。每刻默认构造 `Action{}` 会让本刻送入队列的舰舵目标回到零，空中既有任务继续。合法行中不存在的装备号、尚未装填的炮座、对战斗机下达的投放命令等在游戏内被忽略。拼错的动作枚举或缺少字段会造成协议弃权。

### 可以直接输入选手的首刻样例

这两行由第六版裁判为一场双席死斗生成。两艘自选舰都使用空装备清单。席 0 为 DD，第一次观察有自己的快照，席 1 从未目击。保存为文本并重定向给选手即可检查它能否解析到第 0 刻。

```text
WARSHIP/6 0 ffa 20 3600 120000 strait 1000 0 0 0 2 dd 0 7500 0.612991 8 110000 60000 180 ca 1 9250 0.752334 15 10000 60000 0 6 42000 46000 5400 78000 74000 5400 56000 70000 4000 64000 50000 4000 32000 82000 7400 88000 38000 7400 0 0 0 9573 2 1388 3432 1.0 4444 1388 92.832129 0 38.1 1.0 1152 66.66 59.994 125.0 0.6424718754815842 31.309 0 0 0 6 1 2 2 10.0 0 0.0 1.2 1.1 4341 3432 198.777825 0 95.7 2.0 911 32.568 26.054 171.42857142857142 1.9972262954260374 20.168 0 0 0 9 2 4 3 22.0 0 0.0 1.2 1.1
F 0 0 0 0 2 1 0 1 0 1 0 dd 110000 60000 0.0 0.0 180.0 0.0 0.0 38.1 38.1 1.0 345 1 0 0 -1 0 2 0 0 0 0 0 0 0 0
```

开头的 C++ 示例会返回下列完整动作。自行实现协议时，短写为 `0 50 0 -1 HE 0 0` 也有效。

```text
0 50 0 -1 HE 0 0 -1 -1 NONE 0 0 0 0 0 0
```

历史 `--rules 4`、`--rules 5` 和 `duel-v3` 各有自己的首包和字段布局。当前 C++ SDK 会按开局版本选择解析器。逐字段实现可核对裁判的编码函数及动作解析器。[protocol.py](protocol.py)

### 碰撞在观察与回放中的表示

第六版选手可从下一刻的舰船快照读取碰撞后的 `hp`、`vx`、`vy`。JSON 回放的 `frames[].events` 对每艘受损舰记录一条 `collision`。其中 `target` 是受损席位，`owner` 是与其相撞的另一席，`closing_speed` 是接触时的法向接近速度（m/s），`damage` 是按受损舰最大耐久计算的标称 HP 伤害，`x`、`y` 是该事件的地图坐标。实际耐久以该刻舰船快照为准。碰撞导致的沉没用 `sink` 事件的 `cause="collision"` 标记。

回放顶层的 `collision_damage` 记录三个参数。`max_hp_fraction` 是单次碰撞的最大扣血比例，`speed_at_max` 是达到上限时的接近速度（m/s），`release_gap` 是再次结算碰撞所需超过的船壳间距（米）。

回放事件 `boundary` 的 `owner` 指触边的舰船，`x,y` 是船壳接触外框的位置。`side` 取 `west/east/south/north`，其中西、南两边分别对应 x=0、y=0。持续顶住同一边时最多每 8 刻续亮一次。该事件只供显示，单席视野只显示队友和已发现敌舰的触边光幕。

第六版的 `air_torpedo_arming_distance_v6` 给出空投雷预备航程（400 米），船厂目录的同名参数为 `air_torpedo_arming_distance`。空投雷提前触舰会产生 `type="splash", reason="unarmed"`，该发伤害为零。火炮 HE 的基础威力和最低伤害比例可以从 `gun_profiles` 的 `he` 和 `he_floor` 读取。

鱼雷机收到有效 `ATTACK` 后飞向投放点。进入 `air_torpedo_approach_radius_v6`（3,000 米）后，观察中的机群状态从 `attack` 变为 `dive`。该状态锁定 `air_torpedo_dive_ticks_v6`（60 刻），期间防空伤害乘 2。队友可以根据共享的机型、状态和高度判断投放进度。JSON 回放在俯冲帧另记录 `dive_remaining`，俯冲开始事件 `dive` 提供 `duration`（刻）与 `aa_multiplier`。
