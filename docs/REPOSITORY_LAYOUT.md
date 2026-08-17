# Recommended Repository Layout

The existing project should not be reorganized by ad-hoc moving of files. First install the demo package, then gradually place future public documentation and scripts into the following stable layout.

```text
llm-eco-agent/
├── README.md                         # Public project overview and quick start
├── demo/                             # One-command, presentation-ready demo
│   ├── run_demo.sh
│   ├── README.md
│   ├── RESULTS.md
│   ├── DEMO_TALK_TRACK.md
│   └── github-gitignore-snippet.txt
├── docs/                             # Public research documents
│   ├── REPOSITORY_LAYOUT.md
│   ├── GITHUB_PUBLISH_CHECKLIST.md
│   ├── experiment_protocol.md
│   └── calibration_boundary.md
├── src/                              # Executable controller and OpenROAD wrappers
├── configs/                          # Public action masks and case manifests
├── skills/                           # Public skill schemas and non-sensitive cards
├── cases/                            # Case definitions
│   └── <case-id>/
│       ├── visible/                  # Git-tracked public manifest only
│       └── hidden/                   # Never commit: derate targets/factors/oracle answers
├── runs/                             # Local runtime artifacts; mostly ignored
│   ├── formal_experiments/           # Keep only selected sanitized summaries
│   ├── episodes/                     # Ignore ODBs, logs and private states
│   └── oracle_workspace/             # Never commit
└── data/                             # Optional public static result tables
```

## Do now

Keep `src/`, `configs/`, `skills/`, `cases/` and `runs/` where they are. Add only the new `demo/` and `docs/` directories. Do not attempt to clean hundreds of historical runs before the demo; Git ignore rules and a staged public export are safer than destructive deletion.

## Do later

After L1/L2 cases are oracle-verified, copy only their **sanitized manifests, final aggregate tables and selected public trajectory summaries** into `data/` or `docs/`. Keep raw ODBs, hidden perturbations and oracle artifacts local.
