# L1 Smoke-02：Oracle-Verified Buffer-Fault Repair

## 结论

在 JPEG / ASAP7 / 680 ps 的 L1 private seed 上，DeepSeek-V4-Flash 在明确的
atomic-action mask 下完成两次经过 preview/commit gate 的单实例
`remove_buffer` 操作。最终 worst reg2reg setup slack 从 fault seed 的
**−20.060 ps** 恢复为 **+6.632 ps**，与 clean reference **+6.632 ps** 精确一致。

该数值来自 `report_checks -path_delay max -path_group reg2reg -format json`
的结构化 first worst path，而不是 `report_wns` 的 violation-summary 0.00。

| 状态 | ODB / SHA-256 | 精确 worst setup slack | 相对 clean |
|---|---|---:|---:|
| Clean reference | `6_final.odb` / `68d0be…0686bf` | +6.632 ps | 0.000 ps |
| L1 fault seed | `fault_seed.odb` / `1fccc1…e284dd` | −20.060 ps | −26.692 ps |
| Agent repaired | `l1-smoke-02/state_002.odb` / `ff4a4f…bb357d` | +6.632 ps | 0.000 ps |

## 执行与安全契约

| 项目 | 结果 |
|---|---|
| Accepted commits | 2 / 10 |
| Observations | 18 / 25 |
| Previews | 7 / 10 |
| 原子 action family | `remove_buffer` |
| 每次 native removal | 恰好 1 个 buffer |
| Automatic repair | 未调用 |
| Reference ODB | 未修改 |
| Hidden derate / oracle answer | 未暴露给 agent |

## 可复核位置

| Artifact | 路径 |
|---|---|
| Episode manifest | `runs/episodes/l1-smoke-02/manifest.json` |
| Full trajectory | `runs/episodes/l1-smoke-02/llm_agent_trajectory/events.jsonl` |
| Final ODB | `runs/episodes/l1-smoke-02/states/state_002.odb` |
| Clean exact path report | `runs/exact-setup-slack-20260816-194136/worst_setup_path.json` |
| Seed exact path report | `runs/exact-setup-slack-20260816-194152/worst_setup_path.json` |
| Repaired exact path report | `runs/exact-setup-slack-20260816-194206/worst_setup_path.json` |

## 合理能力主张与边界

本 run 支持的结论是：在一个 oracle-verified、两步必要的 buffer-removal
L1 case 上，模型能够利用 current-state timing observation、local cone 和
state-bound preview，执行两次安全的显式 atomic action，并恢复到 clean
reference 的真实 worst-path slack。

本 run 不支持的结论是：模型已经解决了任意 ECO、具备无监督长期学习能力、或
已经验证 L2/L3 复杂规划能力。后续 case 必须独立 oracle-verified，且要保留
相同的 trajectory、exact WNS 与 leave-one-out 证据。
