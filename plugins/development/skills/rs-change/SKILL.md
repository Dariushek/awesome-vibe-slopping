---
name: rs-change
description: Implement a small, clear change without a spec, such as a simple user story or a technical change with no new business logic. Use when the user asks for a small feature, a refactor, a dependency update or a configuration change.
---

# Change

If the project has `.agents/overrides/rs-change.md`, read it first. Where it conflicts with this skill, it wins.

## Steps

1. **Context.** Read the project's AGENTS.md, the ADRs and the code the change touches.
2. **Contract.** In chat, not in a file:
   - For a user story: 1 to 3 scenarios in Given/When/Then with concrete values.
   - For a technical change: what must stay the same and how that is proven, such as the existing tests or a build.

   Each item gets a verification method from rs-spec: `test` by default, `command`, `agent check` or `manual` with a reason.

3. **Plan.** In chat, split the work into tasks, each with ID, Goal, Files, Model and the tasks it depends on. Choose `Model` by rs-plan's rules. Most changes are one task. Show the contract and the plan together and wait for the user's OK.
4. **Implement.** Run the tasks in dependency order, each on a subagent on its model, mapped as in rs-run-plan's Dispatch step. Give it the contract, the task and what earlier tasks changed. Tell it to change only the task's files, to write `test` items as failing tests first, then the code that makes them pass, and not to commit. A task that reports blocked or leaves failing tests runs again on the next model up with the reason, until `high`. When a `high` run fails, stop and report why. Without subagents, do the tasks yourself. For a technical change, the tests are green before and after.
5. **Verify.** Every item by its method. A UI change always gets an agent check with the playwright skill. Ask the user to confirm `manual` items.
6. **Record.** Write `docs/changes/YYYY-MM-DD-<slug>.md` from the template below.
7. **Commit.** Run rs-check-and-commit. The record goes in the same commit.
8. **Review.** Run rs-review.

## Change record template

```markdown
# Title

- Date: YYYY-MM-DD
- Kind: bug | change | spec

## Problem

What was wrong or what was needed, and who noticed.

## Cause

Bugs only: the root cause, with file and line.

## Contract

The scenarios or the "stays the same" list agreed in chat, each with its test name.

## Done

What changed and why this way. Each task with the model that finished it.

## Verification

| ID | Method | Result | Evidence |
|----|--------|--------|----------|
| S1 | test | pass | OrderTests.S1_valid_order_is_placed |

## Review

Filled by rs-review.
```

For `Kind: spec`, Problem is one line and the rest is a link to the spec folder.

## Stop and propose rs-spec when

- The change brings new domain concepts, states or business rules.
- More than one question is open after the contract.
- It needs an architecture decision.
- It grows past one commit.
