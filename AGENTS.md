# Working on this repo

This repo is the harness source of truth. Layout and usage: README.md.

- Write for any agent. No vendor names in rules unless the rule is vendor-specific.
- Rules: one topic per file, start with a `##` heading, numeric prefix sets order.
- Skills: `skills/<name>/SKILL.md` with `name` equal to the directory and a `description` saying when to use it. Right after the title, point to the project override `.agents/overrides/<name>.md`.
- Agents: `agents/<name>.md` with `name` equal to the file stem and a `description`.
- Nothing project-specific here. Project facts stay in the project's own AGENTS.md, outside the generated block.
- Bump the bundle `version` on every change.
- `bin/harness check` fails when a changed bundle has no version bump, also per commit with `--since <rev>`, a skill it refers to is outside the bundle and its dependencies, descriptions drift, copies of one file differ or `claude plugin validate` fails.
- A file several bundles need, such as `hooks/shell_commands.py`, is an equal copy in each, since one plugin cannot reach into another.
- Change `bin/harness` or a bundle script with a test in `tests/`.
- `bin/harness` is Python standard library only.

<!-- harness:begin generated from awesome-vibe-slopping, edit there -->
## Validation

- Validation commands live in `.agents/validation.json`, owned by the project. `commit` runs before every commit and merge, `push` before every push.
- Git hooks in `.githooks/` enforce them. Never bypass a hook with `--no-verify`.
- If `core.hooksPath` is unset and `.githooks/` exists, set it with `git config core.hooksPath .githooks`. Never unset it or point it elsewhere.
- `.githooks/validate commit` must pass before reporting work as done, `.githooks/validate all` before a push or pull request. Never report done while a command fails.
- A stage that passed on the same working tree is skipped, so run it freely.
- The project's CI runs `.githooks/validate all` on every push and pull request. When it is missing, say so and offer to add it.
- Check CI after a push and report a failed run with its cause. Someone else may have pushed, so check the branch's last run before starting a change too.
- A command can take only the changed files: `{changed}` or `{changed:*.cs,*.ts}` in it is replaced with them, and the command is skipped when there are none. In CI it means every tracked file. Use it for formatters and per-file linters, never for builds, tests or analysis that spans files.
- A command can name the files it depends on: `{"command": "dotnet test", "paths": ["!docs/*", "!*.md"]}`. It is skipped while they are the same as when it last passed. Leave out what cannot matter, and give commands that build on each other the same `paths`.
- `{python}` in a command is the interpreter running the hook. Use it to run Python scripts, so they run the same on every system.

## After edit

- Hooks run the project's formatters from `.agents/after-edit.json`: `edit` after each edit, `finish` when an agent or a subagent ends its turn.
- Commit what they change as it is, even in lines you did not write. Never undo it, and never tell a subagent to.
- In an agent without these hooks, run the `finish` commands yourself on the files you changed, before the last commit.
<!-- harness:end -->
