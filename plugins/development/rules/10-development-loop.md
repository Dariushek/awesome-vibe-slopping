## Development loop

Pick the path before writing code:

- Broken behavior: rs-fix-bug.
- A small, clear change with no new business rules: rs-change.
- Anything else: rs-spec, then rs-ui-design if users see the change, then rs-plan. Then run each task with rs-implement-task, or all of them with rs-run-plan. With several approved plans, rs-run-plan runs them one after another.

When a light path hits its stop conditions, switch to rs-spec.

Every finished change gets rs-review. rs-fix-bug, rs-change and rs-run-plan run it themselves; after tasks run by hand, run it after the last one.

Every finished plan also gets rs-verify, after rs-review. rs-run-plan runs it itself; after tasks run by hand, run it after the last one.

`.githooks/check-specs` checks the structure of specs and plans: statuses, IDs, verification methods and that every scenario is covered by a task. The `commit` commands in `.agents/validation.json` run it. When it is missing there, add `{python} .githooks/check-specs {changed:docs/specs/*}`.

Every change leaves a record in `docs/changes/`: what the problem was, what was done and the review.
