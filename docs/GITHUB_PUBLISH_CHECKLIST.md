# GitHub Publication Checklist

Before creating a public repository, confirm the following.

1. No API key, `.env` file, Docker credential or personal path is tracked.
2. No `cases/**/hidden/` file is tracked.
3. No private oracle workspace, raw ODB, SPEF, DEF, GDS or generated raw log is tracked.
4. Public formal-run artifacts are reviewed manually; a system plan may be public only if it contains no hidden perturbation data or reference answer.
5. The README states that current resize-only calibration is an action-space boundary, not a solved L1/L2 benchmark.
6. The demo is run once from a clean shell with Docker enabled.

Use `git status --ignored` and `git check-ignore -v <path>` before the first commit. Do not publish until the hidden perturbations and oracle answers are confirmed excluded.
