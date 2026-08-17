#!/usr/bin/env bash
# Apply only after the clean-src package has been extracted. It removes root
# duplicates that are now implemented under src/{runtime,actions,agents,...}.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

required=(src/runtime/eco_runtime.py src/actions/preview_action.py src/agents/deepseek_agent_episode.py src/observations/observe_dynamic.py src/tools/measure_exact_setup_slack.py src/oracles/private/oracle_l1_buffer_seed_search.py src/legacy/episode_auto.py)
for file in "${required[@]}"; do
  [[ -f "$file" ]] || { echo "missing canonical file: $file" >&2; exit 2; }
done

STAMP="$(date +%Y%m%d-%H%M%S)"
mkdir -p "archive/src-root-before-clean-$STAMP"
if [[ -d src/oracle_workspace ]]; then
  mv src/oracle_workspace "archive/src-root-before-clean-$STAMP/oracle_workspace"
fi

rm -f \
  src/audit_memory_use.py src/case_runtime.py src/commit_resize.py \
  src/deepseek_agent_episode.py src/deepseek_policy.py \
  src/deepseek_system_plan_policy.py src/deepseek_tool_policy.py \
  src/eco_runtime.py src/formal_deepseek_episode.py \
  src/inspect_candidates.py src/inspect_candidates_dynamic.py \
  src/inspect_local_cone.py src/inspect_local_cone_dynamic.py \
  src/inspect_system_cluster.py src/knowledge_memory.py \
  src/learn_from_episode.py src/measure_exact_setup_slack.py \
  src/measure_ppa.py src/observe.py src/observe_dynamic.py \
  src/oracle_*.py src/preview_action.py src/preview_buffer.py \
  src/preview_resize.py src/preview_sequence.py src/skill_memory.py \
  src/episode.py src/episode_auto.py src/episode_deepseek.py \
  src/episode_frontier.py src/episode_view.py

find src -type d -name __pycache__ -prune -exec rm -rf {} +
find src -type f -name '*.pyc' -delete

echo 'clean_src_layout=ok'
echo 'canonical source tree:'
find src -maxdepth 2 -type d | sort
