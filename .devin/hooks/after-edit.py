#!/usr/bin/env python3
"""Run the project's commands on files the agent changed, such as formatters.

Usage: after-edit [record|edit|finish], with the hook call as JSON on standard
input, from Claude Code, Codex or Devin.

Commands come from .agents/after-edit.json:

    {"edit": ["..."], "finish": ["..."]}

A plain list is the `edit` list. `edit` runs after each file edit, on that
file, in the repository or worktree that holds it.

`finish` runs in order when the agent or a subagent finishes its turn, in every
tree where it edited a file or committed, and for the main agent in its own tree
too. `record` runs before each shell command and notes the trees it commits in.
`finish` takes the uncommitted files and those of the user's commits, merged ones
too, whatever wrote them, unless an earlier `finish` left them as they are now.
Agents commit as the user, so commits of others stay out of it.

`{changed}` becomes the files, `{changed:*.cs,*.ts}` those matching a pattern,
and a command whose placeholder matches nothing is skipped. A second colon joins
the files into one argument: `--include={changed:*.cs:;}` gives `--include=a.cs;b.cs`.
`{python}` is this interpreter.

A failing `edit` command never blocks: its output goes back to the agent as
context. A failing `finish` command sends the agent back to fix it, once per tree.
One that changes a committed file sends it back to commit the change, and again
when the agent undoes it, twice a turn at most.
"""

import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True  # no cache next to the hooks in the project

from shell_commands import commands as shell_calls, git_call

CONFIG = Path(".agents") / "after-edit.json"
RECORD, EDIT, FINISH = "record", "edit", "finish"
STAGES = (EDIT, FINISH)
PATH_FIELDS = ("file_path", "notebook_path", "path", "target_file", "filename", "file")
# A patch names its files in headers, such as `*** Update File: src/a.cs`.
PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.MULTILINE)
PROJECT_DIRS = ("CLAUDE_PROJECT_DIR", "DEVIN_PROJECT_DIR")
CHANGED = re.compile(r"\{changed(?::([^}:]*))?(?::([^}]+))?\}")
CMD_VARIABLE = re.compile(r"%[^%]+%")
PYTHON = "{python}"
TIMEOUT = {EDIT: 60, FINISH: 600}
OUTPUT_LIMIT = 2000
# Git commands that make commits.
COMMITS = {"commit", "merge", "cherry-pick", "revert", "rebase", "am"}
# Per tree: since when commits count, and how the last finish ended.
STAMP_FILE = "harness-after-edit.json"
# In the shared git directory: the trees each agent changed, and the state every finish left files in.
STATE_DIR = "harness-after-edit"
FINISHED_FILE = "finished"
FINISHED_KEPT = 10_000  # lines
COMMITS_KEPT = 30 * 24 * 60 * 60  # seconds
PATHS_TEXT = {"encoding": "utf-8", "errors": "surrogateescape"}
LOGS_KEPT = 7 * 24 * 60 * 60  # seconds, for a session that ended without a finish
MAIN_AGENT = "main"
ASK_LIMIT = 2  # times a turn, to commit
UNCOMMITTED = (
    "after-edit: the project's formatters changed committed files in {root}. "
    "Commit the result as it is, even in lines you did not write. Never undo it:\n{files}"
)


def quote(names, windows=os.name == "nt"):
    """Shell arguments. cmd.exe takes `&` and friends literally only inside double quotes."""
    if windows:
        return " ".join(f'"{name}"' for name in names)

    return shlex.join(names)


def matches(name, patterns):
    """Whether a file matches a pattern and none that starts with `!`. With only such ones, every other file matches."""
    wanted = [pattern for pattern in patterns if pattern[:1] != "!"]
    unwanted = [pattern[1:] for pattern in patterns if pattern[:1] == "!"]
    found = not wanted or any(fnmatch.fnmatch(name, pattern) for pattern in wanted)
    return found and not any(fnmatch.fnmatch(name, pattern) for pattern in unwanted)


def matching(files, patterns):
    listed = [pattern.strip() for pattern in (patterns or "").split(",") if pattern.strip()]
    return [name for name in files if matches(name, listed)]


def expand(command, files):
    """The command for these files, None when a placeholder matches none of them."""
    if any(not matching(files, patterns) for patterns, _ in CHANGED.findall(command)):
        return None

    def fill(match):
        found = matching(files, match.group(1))
        separator = match.group(2)
        return quote([separator.join(found)]) if separator else quote(found)

    return CHANGED.sub(fill, command.replace(PYTHON, quote([sys.executable])))


def git(root, *args, env=None):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, encoding="utf-8", errors="replace", env=env)


def toplevel(start):
    result = git(start, "rev-parse", "--show-toplevel")
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 else None


def working_folder(call):
    """The agent's cwd. It wins over the project dir, since it moves into worktrees and the project dir does not."""
    folders = (call.get("cwd"), project_folder())
    return next((Path(folder) for folder in folders if folder and Path(folder).is_dir()), Path.cwd())


def project_folder():
    return next((os.environ[name] for name in PROJECT_DIRS if os.environ.get(name)), None)


def shared_git_dir(folder):
    """The git directory a repository's worktrees share."""
    path = git(folder, "rev-parse", "--git-common-dir").stdout.strip()
    return (Path(folder) / path).resolve() if path else None


def load_config(root):
    """Commands per stage."""
    try:
        config = json.loads((root / CONFIG).read_text(encoding="utf-8"))
    except OSError:
        return {}
    except ValueError as error:
        raise SystemExit(f"after-edit: {CONFIG}: invalid JSON: {error}") from error

    config = {EDIT: config} if isinstance(config, list) else config
    if not isinstance(config, dict):
        raise SystemExit(f"after-edit: {CONFIG} must be a list or an object of lists")

    unknown = sorted(set(config) - set(STAGES))
    if unknown:
        raise SystemExit(f"after-edit: {CONFIG}: unknown keys {', '.join(unknown)}, use {' and '.join(STAGES)}")

    for stage in STAGES:
        listed = config.get(stage, [])
        if not isinstance(listed, list) or not all(isinstance(c, str) for c in listed):
            raise SystemExit(f"after-edit: {CONFIG}: {stage} must be a list of command strings")

    return config


def named_files(tool_input):
    names = [str(tool_input[f]) for f in PATH_FIELDS if tool_input.get(f)]
    for value in tool_input.values():
        if isinstance(value, str):
            names += PATCH_FILE.findall(value)

    return names


def inside(root, names):
    """Existing files among the names, relative to the root, posix style."""
    found = []
    for name in names:
        path = (root / name).resolve()
        if not path.is_file() or (CMD_VARIABLE.search(name) and os.name == "nt"):
            continue

        try:
            relative = path.relative_to(root).as_posix()
        except ValueError:
            continue

        if relative not in found:
            found.append(relative)

    return found


def edited_files(call, root):
    """Edited files by the repository or worktree holding them, relative to it."""
    tool_input = call.get("tool_input")
    by_root = {}
    for name in named_files(tool_input if isinstance(tool_input, dict) else {}):
        path = (root / name).resolve()
        owner = (toplevel(path.parent) if path.parent.is_dir() else None) or root
        for relative in inside(owner, [str(path)]):
            files = by_root.setdefault(owner, [])
            if relative not in files:
                files.append(relative)

    return by_root


def committed_trees(text, start):
    """Repositories and worktrees where a shell line commits or merges."""
    for command in shell_calls(text, str(start)):
        action, _, options = git_call(command)
        if action in COMMITS:
            named = [os.path.expanduser(value) for option, value in zip(options, options[1:]) if option == "-C"]
            folder = Path(command.folder, *named)
            tree = toplevel(folder) if folder.is_dir() else None
            if tree:
                yield tree


def log_path(call):
    """The agent's own log, where its session started, since it may finish in another folder than it worked in."""
    shared = shared_git_dir(project_folder() or working_folder(call))
    names = [str(name) for name in (call.get("session_id"), call.get("agent_id") or MAIN_AGENT) if name]
    agent = re.sub(r"[^\w.-]", "_", "-".join(names))
    return shared / STATE_DIR / f"{agent}.txt" if shared else None


def recorded_trees(log):
    return [Path(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.is_file() else []


def start_counting(root):
    """Commits count from the first hook call in the tree, in the main checkout also from the first in a worktree."""
    shared = shared_git_dir(root)
    for stamp in (stamp_path(root), shared / STAMP_FILE) if shared else ():
        if not load_stamp(stamp):
            save_stamp(stamp, since=int(time.time()))


def record(root, call):
    """Note that the agent changed something in the tree."""
    start_counting(root)
    log = log_path(call)
    if log and root not in recorded_trees(log):
        log.parent.mkdir(exist_ok=True)
        with log.open("a", encoding="utf-8") as out:
            out.write(f"{root}\n")


def drop_old_logs(folder):
    for log in folder.glob("*.txt"):
        if time.time() - log.stat().st_mtime > LOGS_KEPT:
            log.unlink(missing_ok=True)


def listed(root, command, *args, stdin=None):
    """Entries a git command lists, none when it fails, such as for HEAD before the first commit."""
    text = stdin.encode() if stdin is not None else None
    result = subprocess.run(["git", command, "-z", *args], cwd=root, capture_output=True, input=text)
    entries = result.stdout.decode("utf-8", "surrogateescape").split("\0") if result.returncode == 0 else []
    return [entry for entry in entries if entry]


def file_states(root, tree):
    """Each file in a tree or commit with its state, as `content-id path`."""
    entries = (entry.partition("\t") for entry in listed(root, "ls-tree", "-r", tree))
    return {name: f"{about.split()[-1]} {name}" for about, _, name in entries}


def committed_states(root, since):
    """States the user's commits gave files since then. Of a merge only files it changed itself, such as conflicts."""
    user = re.search(r"<.+>", git(root, "var", "GIT_AUTHOR_IDENT").stdout)
    if not user:
        return set()

    commits = git(root, "rev-list", f"--max-age={since}", "--fixed-strings", f"--author={user[0]}", "HEAD").stdout
    changes = listed(root, "diff-tree", "-r", "-c", "--root", "--no-commit-id", "--stdin", stdin=commits)
    return {f"{about.split()[-2]} {name}" for about, name in zip(changes[::2], changes[1::2])}


def tree_hash(root):
    """Tree of the working directory as it is now, untracked files included."""
    index = git(root, "rev-parse", "--git-path", "index").stdout.strip()
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "index"
        if index and (root / index).is_file():
            shutil.copy2(root / index, scratch)  # git needs its date to notice a change in the second of a commit

        env = {**os.environ, "GIT_INDEX_FILE": str(scratch)}
        if git(root, "add", "-A", env=env).returncode != 0:
            return None

        result = git(root, "write-tree", env=env)
        return result.stdout.strip() if result.returncode == 0 else None


def stamp_path(root):
    path = git(root, "rev-parse", "--git-path", STAMP_FILE).stdout.strip()
    return root / path if path else None


def load_stamp(path):
    """What was saved for the tree, None before the first note or finish there."""
    try:
        stamp = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

    return stamp if isinstance(stamp, dict) else None


def save_stamp(path, since, asked=0, failed=""):
    """`asked` is how often the agent was asked to commit in its turn, `failed` the tree a command last failed on."""
    path.write_text(json.dumps({"since": since, "asked": asked, "failed": failed}), encoding="utf-8")


def finished_path(root):
    return shared_git_dir(root) / STATE_DIR / FINISHED_FILE


def finished_states(root):
    """States in the order they were left, oldest first."""
    path = finished_path(root)
    return dict.fromkeys(path.read_text(**PATHS_TEXT).split("\n")[:-1]) if path.is_file() else {}


def add_finished(root, states):
    path = finished_path(root)
    path.parent.mkdir(exist_ok=True)
    kept = [*finished_states(root), *states][-FINISHED_KEPT:]
    path.write_text("".join(f"{state}\n" for state in kept), **PATHS_TEXT)


def run(root, line, timeout):
    """Output of a failing command, empty when it passed."""
    try:
        result = subprocess.run(
            line, shell=True, cwd=root, capture_output=True, text=True, errors="replace", timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"timed out after {timeout}s"

    if result.returncode == 0:
        return ""

    output = (result.stdout + result.stderr).strip()
    return output[-OUTPUT_LIMIT:] or f"exit code {result.returncode}"


def run_all(root, commands, files, stage):
    problems = []
    for command in commands:
        line = expand(command, files)
        failure = run(root, line, TIMEOUT[stage]) if line else ""
        if failure:
            problems.append(f"after-edit: {line} failed:\n{failure}")

    return problems


def config_for(tree, root, config):
    """The tree's own config, else the agent's for a worktree of the same repository. Invalid raises SystemExit."""
    if tree == root or (tree / CONFIG).is_file():
        return load_config(tree)

    return config if shared_git_dir(tree) == shared_git_dir(root) else {}


def before_shell(call, root, config):
    if config.get(FINISH):
        start_counting(root)

    tool_input = call.get("tool_input")
    text = tool_input.get("command") if isinstance(tool_input, dict) else None
    for tree in committed_trees(text, working_folder(call)) if isinstance(text, str) else ():
        try:
            wanted = config_for(tree, root, config).get(FINISH)
        except SystemExit:
            wanted = True  # the finish tells the agent what is wrong

        if wanted:
            record(tree, call)


def after_edit(call, root, config):
    problems = []
    for owner, files in edited_files(call, root).items():
        try:
            commands = config_for(owner, root, config)
        except SystemExit as error:
            problems.append(str(error))
            continue

        for path in files:
            problems += run_all(owner, commands.get(EDIT, []), [path], EDIT)

        if commands.get(FINISH):
            record(owner, call)

    if problems:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": "\n\n".join(problems),
        }}))


def finish_tree(root, commands, resumed):
    """What to send the agent back with, if anything. A resumed agent was sent back already in this turn."""
    started = int(time.time())
    stamp = stamp_path(root)
    before = tree_hash(root) if commands and stamp else None
    if not before:
        return []

    saved = load_stamp(stamp)
    last = saved or {"since": started, "asked": 0, "failed": ""}
    if last["failed"] == before and not resumed:
        return []

    head, now = file_states(root, "HEAD"), file_states(root, before)
    uncommitted = {name for name in now if now[name] != head.get(name)}
    committed = committed_states(root, max(last["since"], started - COMMITS_KEPT)) if saved else set()
    finished = finished_states(root)
    left = [
        name for name in sorted(now)
        if now[name] not in finished and (name in uncommitted or now[name] in committed)
    ]
    if not left:
        save_stamp(stamp, last["since"])
        return []

    failures = run_all(root, commands, inside(root, left), FINISH)
    after = tree_hash(root) or before
    result = file_states(root, after)
    if not failures:
        add_finished(root, [result[name] for name in left if name in result])

    problems = [] if last["failed"] == before else failures
    asked = last["asked"] if resumed else 0
    fixed = [name for name in left if name not in uncommitted and result.get(name) != now[name]]
    if fixed and asked < ASK_LIMIT:
        asked += 1
        problems = [*problems, UNCOMMITTED.format(root=root, files="\n".join(fixed))]

    save_stamp(stamp, last["since"], asked, after if failures else "")
    return problems


def finish(call, root, config):
    """Every tree the agent changed, and for the main agent its own tree too."""
    log = log_path(call)
    trees = recorded_trees(log) if log else []
    if not call.get("agent_id") and root not in trees:
        trees = [root, *trees]

    problems, open_trees = [], []
    for tree in trees:
        if not tree.is_dir():
            continue

        try:
            commands = config_for(tree, root, config).get(FINISH, [])
            found = finish_tree(tree, commands, resumed=bool(call.get("stop_hook_active")))
        except SystemExit as error:
            problems.append(str(error))
            continue

        if found:
            problems += found
            open_trees.append(tree)

    if log:
        drop_old_logs(log.parent)
        # The agent is sent back to these, so its next finish looks there again.
        if open_trees:
            log.parent.mkdir(exist_ok=True)
            log.write_text("".join(f"{tree}\n" for tree in open_trees), encoding="utf-8")
        else:
            log.unlink(missing_ok=True)

    if problems:
        print(json.dumps({"decision": "block", "reason": "\n\n".join(problems)}))


def main(argv):
    stage = argv[0] if argv else EDIT
    try:
        call = json.load(sys.stdin)
    except ValueError:
        call = {}

    call = call if isinstance(call, dict) else {}
    folder = working_folder(call)
    root = toplevel(folder) or folder.resolve()
    try:
        config = load_config(root)
    except SystemExit as error:
        if stage == EDIT:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": str(error)}}))
        else:
            print(error, file=sys.stderr)
        return 0

    if stage == FINISH:
        finish(call, root, config)
    elif stage == RECORD:
        before_shell(call, root, config)
    else:
        after_edit(call, root, config)

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
