# Evidence-Gated Learning Policy

Each completed episode preserves a full trajectory under `runs/episodes/`.
When an active DeepSeek episode contains an accepted single-buffer removal
commit, the controller invokes `learn_from_episode.py` at terminal state.

The writeback has two products. First, an immutable episode experience record
is stored under `skills/eco_memory/experiences/`. Second, a scoped skill card
stores only a general, evidence-backed rule: a buffer visible immediately
downstream on a current timing path may be previewed as a removal candidate if
its master appears in the current filtered-buffer catalog.

No learned card may contain a hidden seed's instance name, net, pin, placement,
fault-construction sequence, or oracle answer. A card never authorizes a
commit: the next episode must independently observe current-state evidence,
generate a state-bound candidate, preview it, satisfy physical checks, and pass
the same QoR gate.

Use the following command to inspect the actual use of every skill and
knowledge card in an episode:

```bash
bash scripts/audit_l1_memory.sh l1-smoke-02
```

For a completed historical episode that predates automatic writeback, use this
idempotent one-command migration and audit:

```bash
bash scripts/learn_and_audit_l1.sh l1-smoke-02
```

The report distinguishes four states: retrieval, prompt injection, textual
decision citation, and evidence writeback. Injection does not by itself prove
causal model use; causal claims require an ablation or an enforced citation
protocol.
