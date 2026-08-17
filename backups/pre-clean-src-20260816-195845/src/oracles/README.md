# Private Oracle Boundary

All root-level `oracle_*.py` programs are private case-construction,
fairness-verification, or semantic-diagnostic utilities. They deliberately
remain outside `runtime`, `actions`, and `agents`; no agent controller imports
or executes them. They will be migrated by compatibility wrapper only after
historical command reproductions are archived.

This boundary is substantive: oracle programs may inspect perturbation choices
and solution necessity, while agent-visible tools may inspect only the current
state ODB and execute declared atomic actions through preview/commit gates.
