# awesome-vibe-slopping

Source of truth for coding agent harness across my projects. Provider agnostic first, Claude Code native where it pays off.

## Layout

```
plugins/<bundle>/                 one reusable unit, also a Claude Code plugin
  .claude-plugin/plugin.json      name, version, description
  rules/NN-topic.md               instructions, rendered into AGENTS.md
  skills/<name>/SKILL.md          Agent Skills standard
  agents/<name>.md                subagents
  commands/<name>.md              slash commands
  githooks/<hook>                 git hooks, synced to .githooks/ in every target
  hooks/hooks.json + scripts      agent hooks for Claude Code
  hooks/codex.json, devin.json    the same hooks for Codex and Devin, optional
  validation.json                 gate commands its checks need, sync warns when the project lacks one
  .mcp.json                       Claude Code only, plugin delivery only
.claude-plugin/marketplace.json   lists every bundle
bin/harness                       sync and validation
```

## Bundles

| Bundle          | Contents                                              |
|-----------------|-------------------------------------------------------|
| `communication` | How agents write and talk. Global, also outside code  |
| `coding`        | General rules for working with code                   |
| `engineering`   | Code quality, testing and local infrastructure rules  |
| `git`           | `commit-message`, `pull-request` skills. Global use   |
| `git-hooks`     | `commit-msg` hook enforcing it, `pr-guard` agent hook. Needs `git` |
| `csharp`        | C# language rules, `rs-csharp-performance` on demand  |
| `sql`           | Connections, queries and paging for SQL databases, any stack |
| `dotnet`        | Solution items for docs, pipelines and config, `solution-items` check |
| `browser`       | `playwright` skill                                    |
| `architecture`  | ARCHITECTURE.md, ADRs, architecture tests             |
| `architecture-light` | Short rules in AGENTS.md, no ADRs. Instead of `architecture` |
| `development`   | Bug fix, small change, spec, UI, plan, tasks, review. Needs `git-hooks`, `browser` |
| `validation`    | Build, analysis and test gate enforced by git hooks   |
| `after-edit`    | Formatters and other fixes after each agent edit and at the end of its turn. Needs `validation` |
| `docs`          | `rs-readme`: what to install, how to run and test     |
| `testing`       | Integration tests first, fakes, one e2e per feature. `rs-test-setup`. Needs `engineering` |
| `ansible`       | Idempotent roles, dry runs only, role README as spec. Needs `validation` |
| `notes-links`   | `rs-notes-links`: propose links from a new note to related notes |
| `notes-recipes` | `rs-notes-recipe`: recipe link to a note with a dish photo. Needs `browser`, `notes-links` |
| `notes-tech`    | `rs-notes-tech`: programming article to a note, reviewed against sources. Needs `notes-links`. Draft |
| `notes-places`  | `rs-notes-place`: place link to an entry with a description, map link and website. Needs `browser` |
| `lsavers`       | `rs-lsavers-scripts`: personal Linux scripts kept in the `life-savers` repo. Global. Needs `git` |
| `scratch`       | Helper scripts and working files of agents stay in the project, in `.agents/scratch/`. Global |

## Commands

Skills a user can call, as `/<name>` in Claude Code or by name in other agents.

| Bundle | Command | Does |
|--------|---------|------|
| `git` | `/commit-message` | Write or fix a commit message |
| `git` | `/pull-request` | Write or fix a pull request title and description |
| `browser` | `/playwright` | Drive a real browser |
| `architecture` | `/rs-architecture` | Define or document the architecture in ARCHITECTURE.md |
| `architecture` | `/rs-architecture-decision` | Record an ADR |
| `architecture-light` | `/rs-architecture-rules` | Write short architecture rules into AGENTS.md |
| `development` | `/rs-spec` | Write a feature spec by interview |
| `development` | `/rs-ui-design` | Clickable prototype of an approved spec |
| `development` | `/rs-plan` | Split an approved spec into tasks in PLAN.md |
| `development` | `/rs-implement-task` | Implement one PLAN.md task |
| `development` | `/rs-run-plan` | Run all remaining tasks, or every approved plan |
| `development` | `/rs-change` | Small change without a spec |
| `development` | `/rs-fix-bug` | Reproduce with a failing test, then fix |
| `development` | `/rs-review` | Fresh-agent code review, then fix findings |
| `development` | `/rs-verify` | Check a feature against its spec in the running app |
| `development` | `/rs-check-and-commit` | Run the validation gate, fix, commit |
| `csharp` | `/rs-csharp-performance` | Rules for hot paths, pooling, streaming, AOT and caching |
| `docs` | `/rs-readme` | Write or update the project README |
| `testing` | `/rs-test-setup` | Set up integration, fake and e2e testing |
| `ansible` | `/rs-ansible-change` | Spec a role in its README, write it, dry run against the servers |
| `notes-links` | `/rs-notes-links` | Propose and add links to related notes |
| `notes-recipes` | `/rs-notes-recipe` | Recipe link to a note with a dish photo |
| `notes-tech` | `/rs-notes-tech` | Programming article to a note |
| `notes-places` | `/rs-notes-place` | Place link to an entry in its category note |
| `lsavers` | `/rs-lsavers-scripts` | Create or fix a personal script and keep it in the `life-savers` repo |

Agents in `development` are dispatched by these skills, not called directly.

## Use in a project

```sh
bin/harness sync ~/Projects/Wealfi coding engineering
bin/harness sync ~/Projects/Wealfi          # later: update from .harness.json
```

Always writes a generated block into the project's `AGENTS.md`. Everything outside the block stays yours. Codex reads 32 KiB of it by default and drops the rest, so sync and status warn above that. Targets pick the rest:

| Target          | Writes                                                                   | Read by                                   |
|-----------------|--------------------------------------------------------------------------|-------------------------------------------|
| `agents`        | `.agents/skills/`                                                        | Codex, Cursor, Copilot, Gemini and others |
| `claude`        | `@AGENTS.md` in `CLAUDE.md`, copies to `.claude/skills,agents,commands,hooks`, agent hooks in `.claude/settings.json` | Claude Code |
| `codex`         | `.codex/hooks.json` and scripts in `.codex/hooks/`, for bundles with Codex hooks | Codex |
| `devin`         | `.devin/hooks.v1.json` and scripts in `.devin/hooks/`, for bundles with Devin hooks. Agents in `.devin/agents/`, rebuilt from the bundle's agents on every sync | Devin Desktop, Devin CLI |
| `claude-plugin` | `@AGENTS.md` in `CLAUDE.md`, enables plugins in `.claude/settings.json`  | Claude Code, auto-updates from GitHub     |

Default `--targets agents,claude,codex,devin`. A project synced before a target existed keeps its saved list; pass `--targets` once to change it. Use `claude-plugin` instead of `claude` to stop copying and track this repo live.

`.harness.json` records bundles, targets, source commit and a hash per file. Files changed in the project are skipped on resync unless `--force`.

A bundle can name the bundles it needs under `dependencies` in its `plugin.json`. Sync adds them, unless they are installed globally.

```sh
bin/harness sync ~/Projects/Wealfi --dry-run   # show what would change
bin/harness sync --all                         # resync every project synced from this machine
bin/harness status                             # global and every project: outdated, edited, missing
bin/harness remove ~/Projects/Wealfi           # take the harness out again
```

Projects are remembered in `~/.config/awesome-vibe-slopping/projects.json` from their first sync on. `status` and `sync --all` forget a project that has no `.harness.json` anymore.

## Project overrides

Every skill first reads `.agents/overrides/<skill>.md` from the project when it exists, and that file wins where it conflicts. Use it for project specifics, such as spec location, commit format or extra steps, without forking the skill. Overrides are project files, never synced or overwritten.

## Validation gate

The `validation` bundle syncs `.githooks/` and sets `core.hooksPath` to it, unless the project already uses another hooks path. The hooks run the commands in `.agents/validation.json`, which the project owns:

```json
{
  "commit": ["dotnet build -warnaserror", "dotnet format --verify-no-changes", "dotnet test"],
  "push": ["dotnet test --filter Category=Slow"]
}
```

`pre-commit` and `pre-merge-commit` run `commit`, `pre-push` runs `push`, `.githooks/validate all` runs both. The first failure stops the commit, merge or push. An unknown key is refused as a typo. A stage that already passed on the same working tree is skipped, so a gate run right before the commit is not repeated by the hook. Files that change while it runs count as not checked. The commands check the whole working tree, so `commit` warns when the commit leaves out changed files. A push is refused when the files its commands depend on differ between the commit that goes out and the working tree. A rebase or a cherry-pick runs no commit hook; CI catches those.

A command can take only the changed files:

```json
{
  "commit": ["eslint {changed:*.ts,*.tsx}", "dotnet format --verify-no-changes --include {changed:*.cs}"]
}
```

`{changed}` is replaced with every changed file, `{changed:<patterns>}` with those matching one of the comma-separated patterns. `commit` compares the working tree with `HEAD`, `push` with the upstream branch, or `origin/HEAD` when there is none. Deleted files are left out, untracked ones included. In CI, told by the `CI` or `TF_BUILD` variable, a checkout differs from nothing, so there it means every tracked file. A command with no matching file is skipped, and a list too long for one command line is split over several runs. Use it for formatters and per-file linters; builds and tests stay whole.

A pattern after `!` leaves files out: `{changed:*.cs,!*.g.cs}`. `*` also spans folders.

A command can name the files it depends on, so a commit of docs runs no build and no tests:

```json
{
  "commit": [
    {"command": "dotnet build -warnaserror", "paths": ["!docs/*", "!*.md"]},
    {"command": "dotnet test --no-build", "paths": ["!docs/*", "!*.md"]}
  ]
}
```

The command is skipped while the files matching `paths` are the same as when it last passed. Only patterns after `!` mean everything else. Prefer them: a file you forget then costs a run, not a missed failure. A path that matches no file is refused as a typo. Commands with the same `paths` are skipped or run together, so give a build and the tests using its output the same ones.

`{python}` is replaced with the interpreter running the hook, so a script runs the same on every system: `{python} .githooks/check-specs {changed:docs/specs/*}`.

### What enforces what

| Check | Enforced by | Can be skipped |
|-------|-------------|----------------|
| Build, analysis, tests | `pre-commit`, `pre-merge-commit`, `pre-push` | With `--no-verify` |
| Commit message format, no AI attribution | `commit-msg`, from the `git-hooks` bundle | With `--no-verify` |
| No AI attribution in pull requests | An agent hook, from the `git-hooks` bundle | By a human, and by agents without tool hooks |
| Files outside projects shown in the .NET solution | `.githooks/solution-items`, from the `dotnet` bundle, as a `commit` command | With `--no-verify` |
| Spec and plan structure | `.githooks/check-specs`, from the `development` bundle, as a `commit` command | With `--no-verify` |
| `--no-verify`, changes to `core.hooksPath`, `.githooks/` or `.claude/hooks/`, taking the guard out of the agent settings | An agent hook, from the `validation` bundle | By a human, and by agents without tool hooks |
| Subagents kept to their role: the code reviewer to reading, the verifier and the gate runner to no git changes, the task implementer to no push | An agent hook, from the `development` bundle | By agents without tool hooks |
| Applying a playbook or a changing ad hoc command, which asks the user; opening the vault, which is refused | An agent hook, from the `ansible` bundle | By agents without tool hooks |
| Removing or changing a command in `.agents/validation.json` | The agent hook from the `validation` bundle, which asks the user | By a human, and by agents without tool hooks |
| Any change to the commands in `.agents/after-edit.json` | The agent hook from the `validation` bundle, which asks the user | By a human, and by agents without tool hooks |
| Every command in `.agents/validation.json` | CI running `.githooks/validate all` | No |

CI checks neither commit messages nor pull request texts nor edited hooks.

Devin Desktop and Devin CLI share one engine and get the guard through the `devin` target. Devin cannot ask the user from a hook, so a change that needs approval is refused there with a request to ask. Hooks do not run while a workspace is in Restricted Mode. The Hooks tab of the Customize page in Devin Desktop, or `/hooks` in the CLI, shows whether the guard is loaded. The subagent rules need the caller's name, which only Claude Code passes.

Codex gets the guards through the `codex` target. It runs them only in a trusted project and only after the user reviews them with `/hooks`, again after every change. It cannot ask from a hook either, so what needs approval is refused there too.

Devin gets the agents as translated copies, never written by hand: tool names become Devin's, such as `Bash` to `exec`, and `skills` becomes an instruction to load them, since Devin has no such field. `model` is left out, so Devin uses its default subagent model. `bin/harness check` fails on a tool with no Devin counterpart. Custom subagents are experimental in Devin.

Nothing local is a wall: whoever owns the machine can skip a git hook. The agent hook closes that door for the agent, CI closes it for everyone. A project without CI has defaults, not guarantees.

A minimal CI job, with the project's toolchain set up before the last step:

```yaml
steps:
  - uses: actions/checkout@v7
  - run: python3 .githooks/validate all
```

CI runs every command: no pass is remembered there.

Git hooks and agent hooks reach a project even when their bundle is installed globally, since a global install cannot deliver them.

An optional `run` entry, `{"start": "...", "url": "..."}`, tells agents how to start the app for checks. Without the file, hooks warn and pass. A fresh clone needs one sync, or `git config core.hooksPath .githooks`.

## After edit

The `after-edit` bundle runs the project's commands, such as formatters, on files an agent changed. The project lists them in `.agents/after-edit.json`:

```json
{
  "edit": ["dotnet format whitespace --folder --include {changed:*.cs}"],
  "finish": [
    "dotnet format style --severity info --include {changed:*.cs}",
    "dotnet jb cleanupcode App.slnx --profile=\"Built-in: Full Cleanup\" --no-build --include={changed:*.cs:;}",
    "dotnet format whitespace --include {changed:*.cs}"
  ]
}
```

- `edit` runs after each edit, on that file, in the repository or worktree holding it. Keep it fast, since the agent waits every time. A failing command never blocks; its output goes back to the agent. A plain list is the `edit` list.
- `finish` runs in order when the agent or a subagent ends its turn, in every repository or worktree where it edited a file or committed. For the main agent it always runs in its own checkout. Each worktree runs with its own `.agents/after-edit.json` when it has one.
- `finish` takes every file that is uncommitted or came in a commit of the user, whatever wrote it: an edit tool, the shell or a subagent whose branch was merged. Commits count from the first hook call in the checkout, for 30 days. Files it left as they are now do not run again, and files of others' commits never run.
- A failing `finish` command sends the agent back once with its output, and gets the same files again next time. A change to a committed file sends the agent back to commit it, and again when it undoes the change.
- When two formatters disagree, put the one the `commit` stage checks last, as above. Otherwise the gate refuses what `finish` left.
- Placeholders are those of the validation gate. `{changed:*.cs:;}` joins the files into one argument with `;`, for tools such as `jb` that take a list in one option.
- Commands that only fix belong here, their checks in `commit`, such as `dotnet format style --verify-no-changes`.
- A `finish` command must work on code that does not build yet, such as `jb cleanupcode --no-build`. Otherwise it fails whenever the agent leaves a compile error.

The hooks run these commands without asking, so the `validation` guard asks the user before an agent changes the file. Claude Code, Codex and Devin run them, the last two through their targets. Devin has no hook for subagents that stop, so there their files run when the main agent does.

## Global

```sh
bin/harness global communication browser
bin/harness global                  # later: update from saved bundles
```

Writes the generated block into each user-level instructions file whose agent is installed: `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md`, `~/.gemini/GEMINI.md`, Devin CLI's `~/.config/devin/AGENTS.md`, `%APPDATA%\devin\AGENTS.md` on Windows, and Devin desktop's `~/.devin/global_rules.md`. Skills are copied to `~/.claude/skills/` and, when Codex or Devin is installed, `~/.agents/skills/`. Agents are copied to `~/.claude/agents/` and, translated, to Devin's `~/.config/devin/agents/`. On Windows run `python bin\harness global`. Skills changed outside this repo are skipped unless `--force`.

The list you pass replaces the saved one, and skills of dropped bundles are removed. Bundles and file hashes are saved in `~/.config/awesome-vibe-slopping/global.json`. Global bundles apply everywhere, so leave them out of project syncs; sync warns when rules would apply twice. `bin/harness remove --global` takes it all out.

Plugin only, without sync:

```
/plugin marketplace add Dariushek/awesome-vibe-slopping
/plugin install development@awesome-vibe-slopping
```

A plugin delivers skills, agents, commands and hooks, never rules. Bundles with rules only, such as `engineering`, need a sync.

## Change something

1. Edit under `plugins/`. New bundle: add its directory and an entry in `marketplace.json`.
2. Bump `version` in the bundle's `plugin.json`.
3. `.githooks/validate all`, which runs `bin/harness check` and the tests. The commit hook runs it too. The check also runs `claude plugin validate` when Claude Code is installed; CI always does. CI also runs `bin/harness check --since <base>`, which requires a version bump in every commit that changes a bundle.
4. Commit, push, `bin/harness sync --all`.
