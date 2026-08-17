# Source Tree

`src/` 顶层不再存放可执行实现文件。所有新代码只进入下面的模块；不要重新
创建 root-level wrapper。

| 目录 | 职责 | 常用命令 |
|---|---|---|
| `runtime/` | case config、OpenROAD timing setup、artifact/subprocess infrastructure | 被其他模块 import |
| `actions/` | state-bound preview / commit atomic actions | 被 agent controller 调用 |
| `agents/` | DeepSeek、formal controller、policy 与 memory retrieval | `python3 -m agents.deepseek_agent_episode ...` |
| `observations/` | read-only global/local/system timing observation、candidate catalog、PPA | 被 controller 调用 |
| `tools/` | exact WNS、memory audit、experience writeback | `python3 -m tools.<name>` |
| `oracles/private/` | private seed construction、公平性与诊断；agent 永不 import | 仅研究者运行 |
| `legacy/` | 已归档的旧实验入口；不用于 L1/L2 正式结论 | 仅复现历史结果 |

项目级用户入口位于 `scripts/`：

```bash
bash scripts/run_l1_smoke.sh <episode-id> --max-rounds 25
bash scripts/measure_l1_exact_wns.sh <episode-id>
bash scripts/learn_and_audit_l1.sh <episode-id>
```

完整的新 case 过程、结果路径和清理边界见 `docs/PROJECT_GUIDE_CN.md`。
