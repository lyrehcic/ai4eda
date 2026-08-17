# L1 Demo：JSON + Console 完整演示指南

## 1. Demo 的目标与呈现形式
DeepSeek 从一个 oracle-verified、包含两个 buffer faults 的 JPEG/ASAP7 seed 出发，在不调用自动 timing repair 的情况下，通过两次经过 preview/commit gate 的 `remove_buffer` 原子动作，将真实 worst setup slack 从 **−20.060 ps** 恢复到 clean reference 的 **+6.632 ps**。

## 2. 仓库根目录如何理解

| 目录 | 作用 | Demo 时是否直接修改 |
|---|---|---|
| `src/` | 所有 Python 实现，已经按职责分层 | 只修改 canonical 子目录 |
| `configs/` | case 配置、seed 路径、action mask、预算和安全合同 | 新 case 新建配置，不覆盖 L1 |
| `cases/` | clean/reference 与 private fault seed 的 ODB | 不手动修改 ODB |
| `runs/` | 每次 episode、state、trajectory、preview、OpenROAD raw log、exact WNS | 只读查看；不要删除正式证据 |
| `skills/` | knowledge cards、skill cards、redacted experiences | 由 memory writeback 更新 |
| `scripts/` | 给人运行的稳定命令入口 | 日常优先运行这里的脚本 |
| `docs/` | 汇报级结果、项目导航、demo 讲稿 | 新 case 完成后写入结果总结 |
| `archive/` | 旧工作区和历史文件的归档 | 只读 |
| `backups/` | 安装或清理前的回退副本 | 修复 smoke-03 前保留最新一个 |

## 3. `src/` 每一层的职责

| 层 | 目录 | 主要内容 | 不负责什么 |
|---|---|---|---|
| Runtime | `src/runtime/` | 读取 active case、解析 ODB、建立 STA/RC 环境、管理 artifact 路径 | 不生成 oracle 答案，不决定 agent 动作 |
| Actions | `src/actions/` | `resize_cell`、`insert_buffer`、`remove_buffer` 的 preview、commit、sequence 与安全 gate | 不自动调用 `repair_timing` |
| Agents | `src/agents/` | DeepSeek episode、formal episode、预算、trajectory、tool mask | 不直接写 OpenROAD Tcl |
| Policies | `src/agents/policies/` | system plan 与 tool-selection policy | 不绕过 controller 的 mask |
| Memory | `src/agents/memory/` | knowledge/skill 检索与 context 注入 | 不把 hidden seed 答案写入 prompt |
| Observations | `src/observations/` | 动态 timing path、local cone、system cluster、candidate catalog、PPA 只读观测 | 不修改 state ODB |
| Tools | `src/tools/` | exact WNS、memory audit、learning writeback 等辅助工具 | 不作为自动修复器 |
| Oracles | `src/oracles/private/` | 私有 seed 构造、公平性、leave-one-out 和语义诊断 | 不被 agent 调用 |
| Legacy | `src/legacy/` | 旧 episode、早期 preview/observe 和历史 demo 复现 | 不写新 benchmark 逻辑 |

## 4. L1 Demo 的唯一入口

先使用已经验证过的 private L1 config：

```bash
cd /mnt/d/OpenROAD/llm-eco-agent
export ECO_CASE_CONFIG=configs/jpeg-l1-buffer-seed-01-private.json
```

```bash
bash scripts/run_l1_smoke.sh l1-smoke-04 --max-rounds 20
```

这个入口内部调用 active DeepSeek controller。它从 seed 复制出 `state_000.odb`，按 case 预算运行 observation/thought/tool loop，所有 action 都先 preview，只有满足物理合法性、native action 数量和 QoR gate 才会 commit。

## 5. Console 输出

运行结束时，console JSON 最重要的字段如下：

| 字段 | 解释 |
|---|---|
| `episode_id` | 本次独立实验 ID |
| `terminal_reason` | 为什么停止，例如 `no_legal_tool_remaining`、closure 或 budget exhausted |
| `current_state.index` | 当前已经 commit 的 snapshot 序号；从 0 开始 |
| `current_state.origin` | 说明 state 是 seed copy 还是 accepted action commit |
| `budget` | observations、previews、commits 的实际使用量和上限 |
| `trajectory.events` | 全部事件的 JSONL 路径 |
| `contracts` | reference 是否修改、是否调用自动 repair、是否暴露 hidden derate |
| `learning` | episode 结束后是否写回 verified skill/experience |

一个成功 L1 的摘要应类似：`state_000 → state_001 → state_002`，`commits_used: 2`，`automatic_repair_invoked: false`，`reference_odb_modified: false`。这说明模型完成了两次显式原子 commit，而不是工具偷偷自动修复。

## 6. 思考、决策、回退和 commit 去哪里看

Console 只给摘要；过程在下面的目录：

```text
runs/episodes/<episode-id>/
├── manifest.json
├── states/
│   ├── state_000.odb
│   ├── state_001.odb
│   └── state_002.odb
└── llm_agent_trajectory/
    ├── contexts/round-*.json
    ├── events.jsonl
    ├── runner_state.json
    └── learning_writeback.json
```

`manifest.json` 展示 state 链和 SHA-256；`contexts/round-*.json` 展示每轮给模型的 observation、knowledge/skill context 和 tool mask；`events.jsonl` 是最重要的完整轨迹，按行记录 thought/plan、tool selection、preview、拒绝原因、commit、reflection 和 state transition；`runner_state.json` 是 controller 最终预算与终止状态；`learning_writeback.json` 记录本 episode 是否形成了可泛化经验。

查看 L1 成功轨迹的推荐命令是：

```bash
EP=runs/episodes/l1-smoke-02
cat "$EP/manifest.json"
cat "$EP/llm_agent_trajectory/events.jsonl"
cat "$EP/llm_agent_trajectory/learning_writeback.json"
```

一次模型提出 resize 假设但 preview 退化的事件，说明 controller 会拒绝坏动作；两次 `accepted_remove_buffer_commit`，说明动作经过 gate 后才改变 state；最后一次 terminal event，说明 budget 尚未耗尽且 timing 已经恢复。

## 7. 精确 WNS 怎样测量

不要使用 `report_wns` 的 violation-summary 0.00 作为真实 worst slack。使用统一脚本一次性测量 clean reference、fault seed 和 repaired state：

```bash
bash scripts/measure_l1_exact_wns.sh l1-smoke-02
```

该脚本使用相同 active case 的 SDC、SPEF 和 RC setup，并从结构化 `report_checks -format json` 读取最差 reg2reg setup path 的 slack，单位转换为 ps。正式 L1 结果为：

| 状态 | 真实 worst setup slack |
|---|---:|
| clean reference | **+6.632 ps** |
| L1 fault seed | **−20.060 ps** |
| `l1-smoke-02/state_002` | **+6.632 ps** |

这比“WNS 变成 0，所以没有违例”更强：它证明 repaired state 的真实最差 setup slack 精确回到了 clean reference。

## 8. Skill / knowledge 是否被用到

对已经完成的 episode，可以运行：

```bash
bash scripts/learn_and_audit_l1.sh l1-smoke-02
```

输出会分别列出每张 card 的四种状态：`retrieved_rounds` 表示检索到，`prompt_injected_rounds` 表示放进上下文，`explicit_reference_rounds` 表示模型 decision 文本明确提到它，`writeback_events` 表示 episode 结束或失败后写回了证据。

当前 L1 audit 的真实解释是：knowledge cards 被多轮检索和注入，但没有显式引用；因此只能证明模型看到了它们，不能单凭这条轨迹证明 card 对动作有因果影响。成功的两次 buffer removal 已被写成脱敏的经验和 skill card，保存的是“可观察 downstream filtered buffer 可以先 preview removal，再依赖同状态 QoR gate 决定”，而不是某个 hidden buffer 的名字或答案。

## 9. 一次完整 demo 的现场顺序


```bash
cd /mnt/d/OpenROAD/llm-eco-agent
export ECO_CASE_CONFIG=configs/jpeg-l1-buffer-seed-01-private.json

# A. 运行 agent
bash scripts/run_l1_smoke.sh l1-smoke-demo --max-rounds 25

# B. 查看过程轨迹
cat runs/episodes/l1-smoke-demo/manifest.json
cat runs/episodes/l1-smoke-demo/llm_agent_trajectory/events.jsonl

# C. 测量真实 WNS
bash scripts/measure_l1_exact_wns.sh l1-smoke-demo

# D. 写回并审计学习 card
bash scripts/learn_and_audit_l1.sh l1-smoke-demo
```

