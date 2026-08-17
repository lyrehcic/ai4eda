# Agentic ECO 项目导航与操作手册

## 先看哪里

本项目的**唯一结论入口**是 `docs/results/`，不是终端打印，也不是某一个
OpenROAD raw log。已完成的 L1 结果位于
`docs/results/L1_SMOKE_02_RESULTS.md`。该文件只保存可公开的聚合结论；可复核
的 raw artifact 仍位于 `runs/`，而 private seed 与 oracle workspace 不应公开。

| 你要找的内容 | 固定路径 | 用途 |
|---|---|---|
| L1 最终结论 | `docs/results/L1_SMOKE_02_RESULTS.md` | 导师汇报、论文结果表的单一来源 |
| L1 episode 状态链 | `runs/episodes/l1-smoke-02/manifest.json` | 每一步 state SHA、动作历史和 snapshot 链 |
| L1 全轨迹 | `runs/episodes/l1-smoke-02/llm_agent_trajectory/events.jsonl` | 模型计划、工具选择、preview、commit、reflection |
| L1 最终 ODB | `runs/episodes/l1-smoke-02/states/state_002.odb` | 已修复 state；不可直接覆盖 seed |
| 精确 WNS 原始报告 | `runs/exact-setup-slack-*/worst_setup_path.json` | `report_checks -format json` 的真实 worst setup path |
| L1 private seed | `cases/jpeg-l1-buffer-seed-01/private/fault_seed.odb` | oracle-verified fault state；不得公开或改写 |
| case 行为与预算 | `configs/jpeg-l1-buffer-seed-01-private.json` | action mask、预算、seed 路径与 validation contract |
| memory 使用审计 | `runs/episodes/<id>/llm_agent_trajectory/learning_writeback.json` | 成功经验写回记录；不存在表示该 run 早于自动写回或无合格 commit |

## 重构后每一层做什么

以后只修改下表中与任务对应的 canonical 文件。根目录 `src/*.py` 中列出的
compatibility wrapper 仅为了让旧命令继续能跑，**不要再把新逻辑写回 wrapper**。

| 层 | Canonical 目录 | 职责 | 不应放入的内容 |
|---|---|---|---|
| Case runtime | `src/runtime/` | case config、seed ODB、SDC/SPEF/RC、artifact 路径 | agent prompt、oracle 答案 |
| Atomic actions | `src/actions/` | `resize_cell`、`insert_buffer`、`remove_buffer` 的 preview/commit 与安全 gate | 自动 repair、隐藏扰动 |
| Agent | `src/agents/` | DeepSeek tool mask、预算、context、trajectory、learning trigger | 原始 Tcl、私有 oracle search |
| Measurement / audit | `src/tools/` | exact WNS、memory audit、episode learning writeback | 修改 ODB 的动作 |
| Private oracle | 根目录暂存的 `oracle_*.py`；边界说明在 `src/oracles/` | 生成和验证 fault seed、leave-one-out、公平性 | agent-visible tool |
| Legacy | 根目录 `episode*.py`、部分早期 preview/observe 脚本；边界说明在 `src/legacy/` | 历史 demo / 复现 | 新 benchmark 实现 |
| Config | `configs/` | action contract、case manifest、预算 | private oracle answer |
| Memory | `skills/eco_memory/` | reference knowledge、evidence-backed skill cards、redacted episode experiences | hidden instance/net/pin/placement 答案 |
| Results | `docs/results/` | 汇报级汇总结论 | 大 ODB、私有 log、hidden fault 内容 |

## 日常运行入口

```bash
# 已有 L1 case 的新 smoke
bash scripts/run_l1_smoke.sh l1-smoke-03 --max-rounds 25

# 三状态真实 worst-path WNS：clean / seed / repaired state
bash scripts/measure_l1_exact_wns.sh l1-smoke-02

# 对已完成 episode 写回泛化经验，并审计每张 card 的检索/注入/引用/更新
bash scripts/learn_and_audit_l1.sh l1-smoke-02
```

## 新 benchmark case：标准流程

一个新 case 不是复制 L1 config 后直接跑模型。必须依次完成以下四个阶段。

| 阶段 | 你需要新建/修改的文件 | 必须验收的事实 |
|---|---|---|
| 1. Oracle 构造 | 新的 private oracle 脚本与 `cases/<case-id>/private/fault_seed.odb` | 从 immutable clean reference 出发；真实 STA 产生所需 fault |
| 2. Oracle 公平性 | `oracle_workspace/...` 的 private artifacts | full repair closure；每个 required repair 的 leave-one-out 仍失败；不向 agent 公开 target/answer |
| 3. Case manifest | `configs/<case-id>-private.json` | seed SHA、allowed action family、commit/preview/observation budget、禁用 automatic repair |
| 4. Agent run 与总结 | `runs/episodes/<episode-id>/`、`docs/results/<case-id>.md` | 新 episode ID；轨迹与 exact WNS；将聚合结果写入 docs/results |

### 最小新 case 配置骨架

从 `configs/jpeg-l1-buffer-seed-private.json.template` 复制一个**新的** private
config，绝不覆盖 L1：

```bash
cp configs/jpeg-l1-buffer-seed-private.json.template \
   configs/<new-case-id>-private.json
```

然后只由 oracle 填写 seed 路径与 hash；由研究设计填写 allowed actions 与预算。
例如 L2 要测 insertion，就必须先由 oracle 证明一个可观察的 insertion branch
template 在动作空间中可合法 preview，并且解不是依赖随机 placement 试错。

## 哪些文件可以删除

| 类别 | 现在能否删除 | 原因与做法 |
|---|---|---|
| `__pycache__/`、`*.pyc` | **可以** | Python cache，不含实验事实 |
| `backups/pre-*` | 暂时不要 | 等确认 2–3 次新 run 正常后，再保留一个最近备份、删除其余 |
| `runs/episodes/l1-smoke-02/` | **绝不能删** | 这是已验证 L1 的 audit evidence 与 state chain |
| `runs/exact-setup-slack-*` 三次 L1 测量 | **绝不能删** | 支撑 +6.632 / −20.060 / +6.632 的真实 WNS 结论 |
| `cases/.../fault_seed.odb` | **绝不能删** | 可复现 L1 的 private seed |
| `oracle_workspace/` 与其他旧 `runs/*` | 先归档，不直接删 | 仅在已将需要的 summary/manifest 保存到 docs/results 后，压缩为 `archive/` 再考虑删除原件 |
| 根目录 legacy / oracle `.py` | **不要删除** | 现在仍用于历史复现；新逻辑已在 canonical 层，不必动它们 |
| 下载的旧 patch `.tar.gz` | 可以 | 前提是当前统一包已安装、静态测试和 smoke 均已通过 |

安全清理 Python cache 的唯一推荐命令是：

```bash
find . -type d -name __pycache__ -prune -exec rm -rf {} +
find . -type f -name '*.pyc' -delete
```

除 Python cache 外，先不要执行批量 `rm -rf runs` 或 `rm -rf oracle_workspace`。
这些目录里可能含论文/导师汇报需要的可审计证据。
