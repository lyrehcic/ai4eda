# Legacy Experiment Boundary

Historical development and demo scripts remain at the root of `src/` so prior
commands, screenshots, and experiment artifacts stay reproducible. In
particular, `episode.py`, `episode_auto.py`, `episode_deepseek.py`,
`episode_frontier.py`, and `episode_view.py` are not the active L1 benchmark
entry points.

Use `agents/deepseek_agent_episode.py` for development smoke episodes and
`agents/formal_deepseek_episode.py` for frozen-protocol experiments. Root
compatibility commands dispatch to the same canonical implementation.
