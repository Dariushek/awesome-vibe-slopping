---
name: pull-request
description: Write a pull request title and description following the house rules. Use whenever creating a pull request or asked to write or fix one.
---

# Pull request

If the project has `.agents/overrides/pull-request.md`, read it first. Where it conflicts with this skill, it wins.

A pull request follows the rules of the commit-message skill: the title is the subject, the description the body.

1. The description summarizes every commit in the pull request. Read them with `git log --reverse --format=%B <base>..HEAD`.
2. Group related commits into one point. Leave out fixups of earlier commits in the same pull request.
3. No AI attribution: no "Generated with" line, no Co-Authored-By trailer, no mention of an agent or model.

The `pr-guard` agent hook refuses a pull request that breaks rule 3. Fix the text, never work around the hook.
