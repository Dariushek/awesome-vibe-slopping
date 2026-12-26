#!/usr/bin/env python3
"""Hold each subagent to the shell commands its role needs.

Reads a tool call as JSON on standard input. The `agent_type` field names the
subagent making it. Exit code 2 blocks the call and shows the message to the
agent. The main session and unknown agents are never restricted here.
"""

import json
import re
import sys

sys.dont_write_bytecode = True  # no cache next to the hooks in the project

from shell_commands import commands, flags, git_call, reads_config

BLOCKED = 2
SHOWN = 200  # characters of the refused command

# What each agent may do with the shell.
ONLY_READ = "only read"
NO_GIT_CHANGES = "no git changes"
NO_PUSH = "no push"
RULES = {
    "rs-code-reviewer": ONLY_READ,
    "rs-verifier": NO_GIT_CHANGES,
    "rs-gate-runner": NO_GIT_CHANGES,
    "rs-task-implementer": NO_PUSH,
}
REASONS = {
    ONLY_READ: "This agent only reads. It may run read-only git commands and filters such as grep, head and sed -n.",
    NO_GIT_CHANGES: "This agent must not change the repository through git. It may run read-only git commands.",
    NO_PUSH: "This agent must never push. Report the commit and let the caller decide.",
}

READING_GIT = {
    "blame", "cat-file", "check-attr", "check-ignore", "count-objects", "describe", "diff", "diff-tree", "for-each-ref",
    "grep", "help", "log", "ls-files", "ls-remote", "ls-tree", "merge-base", "name-rev", "range-diff", "rev-list",
    "rev-parse", "shortlog", "show", "show-ref", "status", "var", "version", "whatchanged",
}
# Subcommands that only read with one of these first arguments. "" stands for no argument.
READING_GIT_WITH = {
    "notes": {"list", "show"},
    "reflog": {"", "show"},
    "remote": {"", "-v", "get-url", "show"},
    "stash": {"list", "show"},
    "submodule": {"status"},
    "worktree": {"list"},
}
# `git branch` and `git tag` list until they get a name or one of these options.
CHANGES_REFS = {"branch": set("CDMcdfmu"), "tag": set("Fadefmsu")}
CHANGES_REFS_LONG = (
    "--annotate", "--copy", "--create-reflog", "--delete", "--edit", "--file", "--force", "--message", "--move",
    "--set-upstream-to", "--sign", "--track", "--unset-upstream",
)
LISTS_REFS = ("--contains", "--list", "--merged", "--no-contains", "--no-merged", "--points-at")
WRITES_A_FILE = "--output"

READING_PROGRAMS = {
    ":", "[", "[[", "basename", "cat", "cd", "cmp", "column", "comm", "cut", "date", "diff", "dirname", "echo", "egrep",
    "exit", "false", "fgrep", "file", "fold", "grep", "head", "jq", "ls", "md5sum", "nl", "od", "paste", "printf",
    "pwd", "read", "readlink", "realpath", "rev", "rg", "seq", "sha256sum", "sort", "stat", "tac", "tail", "test",
    "tr", "true", "type", "uniq", "wc", "which",
}
FIND_CHANGES = {"-delete", "-fls", "-fprint", "-fprint0", "-fprintf"}
# sed prints, deletes and substitutes in its output. `w` writes a file, `e` runs a command.
SED_ADDRESS = r"(?:\d+|\$|\\?/(?:\\.|[^/\\])*/)?(?:,[+~]?(?:\d+|\$|/(?:\\.|[^/\\])*/))?\s*!?\s*"
SED_READS = re.compile(SED_ADDRESS + r"(?:[pdqQ=]|s(?P<mark>[^\w\s\\])(?:\\.|(?!(?P=mark)).)*(?P=mark)(?:\\.|(?!(?P=mark)).)*(?P=mark)[gpiI\d]*)?")
AWK_CHANGES = re.compile(r"\bsystem\s*\(|\bprintf?\b[^;}\n]*>|(?<!\|)\|(?!\|)")


def lists_refs(subcommand, arguments):
    """Whether `git branch` or `git tag` only lists."""
    options = [argument.partition("=")[0] for argument in arguments if argument.startswith("--")]
    names = [argument for argument in arguments if not argument.startswith("-")]
    letters = flags(arguments)
    if letters & CHANGES_REFS[subcommand] or any(option in CHANGES_REFS_LONG for option in options):
        return False

    return not names or "l" in letters or any(option in LISTS_REFS for option in options)


def reads_git(command):
    subcommand, arguments, _ = git_call(command)
    if any(argument.startswith(WRITES_A_FILE) for argument in arguments):
        return False

    if subcommand == "config":
        return reads_config(arguments)

    if subcommand in CHANGES_REFS:
        return lists_refs(subcommand, arguments)

    if subcommand == "archive":
        return "o" not in flags(arguments)

    first = arguments[0] if arguments else ""
    return subcommand in READING_GIT or first in READING_GIT_WITH.get(subcommand, ())


def reads_sed(arguments):
    """Whether sed only prints. Scripts it cannot judge count as changing."""
    letters = flags(arguments, valued="el", attached="i")
    if letters & {"i", "f"} or any(argument.startswith(("--in-place", "--file")) for argument in arguments):
        return False

    scripts = [after for before, after in zip(arguments, arguments[1:]) if before in ("-e", "--expression")]
    scripts = scripts or [argument for argument in arguments if not argument.startswith("-")][:1]
    return all(SED_READS.fullmatch(part.strip()) for script in scripts for part in re.split(r"[;\n]", script))


def only_reads(command):
    """Whether a command leaves files and the repository alone."""
    if any(not target.startswith("/dev/") for target in command.writes):
        return False

    program, arguments = command.program, command.arguments
    if program == "git":
        return reads_git(command)

    if program == "sed":
        return reads_sed(arguments)

    if program == "awk":
        return "i" not in flags(arguments, valued="Fvf") and not AWK_CHANGES.search(" ".join(arguments))

    if program == "find":
        return not FIND_CHANGES.intersection(arguments)

    if program == "sort" and "o" in flags(arguments, valued="STkt"):
        return False

    writes = any(argument.startswith(WRITES_A_FILE) for argument in arguments)
    return not program or program in READING_PROGRAMS and not writes


def allowed(rule, command):
    if rule == ONLY_READ:
        return only_reads(command)

    if rule == NO_PUSH:
        return git_call(command)[0] != "push"

    return command.program != "git" or reads_git(command)


def agent_name(call):
    """Name without the plugin prefix: development:rs-verifier is rs-verifier."""
    return str(call.get("agent_type") or "").rsplit(":", 1)[-1]


def main():
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0

    if not isinstance(call, dict) or call.get("tool_name") != "Bash":
        return 0

    rule = RULES.get(agent_name(call))
    tool_input = call.get("tool_input")
    text = str(tool_input.get("command", "")) if isinstance(tool_input, dict) else ""
    refused = next((command for command in commands(text) if not allowed(rule, command)), None) if rule else None
    if not refused:
        return 0

    shown = " ".join(refused.words + [f"> {target}" for target in refused.writes])
    print(f"Blocked: {REASONS[rule]} Refused: {shown[:SHOWN]}", file=sys.stderr)
    return BLOCKED


if __name__ == "__main__":
    sys.exit(main())
