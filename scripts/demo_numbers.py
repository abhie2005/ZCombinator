"""Print the original exploration and latest real run for each learned skill."""
from __future__ import annotations

import argparse

from continuum.ledger import get_ledger
from continuum.models import Run


def format_run(label: str, run: Run) -> str:
    duration = "—" if run.seconds is None else f"{run.seconds:.2f}s"
    cost = "—" if run.cost_usd is None else f"${run.cost_usd:.6f}"
    return (
        f"  {label:<14} {duration:>8} {run.llm_calls:>9} {run.nav_steps:>9}"
        f" {run.interventions:>13} {run.repairs:>7} {cost:>12}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill", nargs="?", help="Only print numbers for this skill")
    args = parser.parse_args()
    ledger = get_ledger()
    names = [args.skill] if args.skill else ledger.list_skill_names()
    for name in names:
        versions = ledger.skill_versions(name)
        runs_by_id = {run.id: run for run in ledger.list_runs(skill=name, modes=["explore", "replay"], limit=-1)}
        for version in versions:
            for task_id in version.learned_from.get("tasks", []):
                for run in ledger.runs_for_task(task_id):
                    if run.mode == "explore":
                        runs_by_id.setdefault(run.id, run)
        runs = sorted(runs_by_id.values(), key=lambda run: (run.created_at, run.id))
        print(name)
        if not runs:
            print("  No real runs recorded.")
            continue
        print(f"  {'Run':<14} {'Time':>8} {'LLM calls':>9} {'Nav steps':>9} {'Interventions':>13} {'Repairs':>7} {'Cost':>12}")
        print(format_run(f"1 ({runs[0].mode})", runs[0]))
        if len(runs) > 1:
            print(format_run(f"{len(runs)} ({runs[-1].mode})", runs[-1]))
    if not names:
        print("No skills recorded.")


if __name__ == "__main__":
    main()
