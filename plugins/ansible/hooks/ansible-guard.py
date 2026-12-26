#!/usr/bin/env python3
"""Keep agents to dry runs against servers and away from decrypted secrets.

Usage: ansible-guard [--no-ask], with the shell tool call as JSON on standard input.

A playbook run without check mode and an ad hoc command that may change a host
ask the user first, also when a script the agent runs does it. Opening the vault
is refused. Exit code 2 blocks the call and shows the message to the agent. A
decision printed as JSON asks the user. An agent that cannot ask, told by its tool
name or --no-ask, is refused instead. Anything it cannot read is let through.
"""

import json
import os
import re
import sys

sys.dont_write_bytecode = True  # no cache next to the hooks in the project

from shell_commands import SHELL_OPTIONS, SHELLS, after_options, commands, flags

BLOCKED = 2
CANNOT_ASK = "--no-ask"
SHELL_TOOLS = {"Bash": True, "exec": False}  # tool name: whether the agent can ask the user

PLAYBOOK, AD_HOC, VAULT = "ansible-playbook", "ansible", "ansible-vault"
LIKE_PLAYBOOK = {"ansible-pull", "ansible-console"}
NAVIGATOR = "ansible-navigator"  # its `run` is ansible-playbook
PYTHON = re.compile(r"python[\d.]*")
VALUED = "BMPTacefilmtu"  # short options of ansible and ansible-playbook that take a value
CHECK = "C"
CHANGES_NOTHING = {
    "--check", "--syntax-check", "--list-hosts", "--list-tasks", "--list-tags", "--help", "-h", "--version",
}
MODULE_OPTION = ("-m", "--module-name")
DEFAULT_MODULE = "command"
READ_ONLY_MODULES = {"ping", "setup", "gather_facts", "service_facts", "package_facts"}
BUILTIN = "ansible.builtin."
OPENS_SECRETS = {"view", "decrypt", "edit"}
# A script the agent runs is read too, so a wrapper such as deploy.sh asks like the playbook it runs.
SOURCE = {"source", "."}
SCRIPT_LIMIT = 64 * 1024
SCRIPT_DEPTH = 2

APPLY_REASON = (
    "This playbook run changes the servers. Agents run playbooks with --check --diff only; "
    "applying is the user's or CI's call."
)
AD_HOC_REASON = "This ad hoc command may change the hosts. Agents run read-only modules or --check only."
VAULT_REASON = (
    "secrets stay encrypted. Never view, decrypt or edit the vault. "
    "Ask the user to change the secret."
)
SCRIPT_REASON = "The script {} runs ansible-playbook without --check. "
CANNOT_ASK_REASON = " This agent cannot ask for approval here, so stop and ask the user to run it."


class Block(str):
    """Why the call must not run."""


class Ask(str):
    """Why the user decides whether the call runs."""


def ansible_call(command):
    """Program and arguments. `python -m ansible playbook` is ansible-playbook."""
    program, arguments = command.program, command.arguments
    if PYTHON.fullmatch(program) and arguments[:2] == ["-m", AD_HOC]:
        tool = f"{AD_HOC}-{''.join(arguments[2:3])}"
        return (tool, arguments[3:]) if tool in (PLAYBOOK, VAULT) else (AD_HOC, arguments[2:])

    if program in LIKE_PLAYBOOK or program == NAVIGATOR and arguments[:1] == ["run"]:
        return PLAYBOOK, arguments

    return program, arguments


def module(arguments):
    for argument, following in zip(arguments, [*arguments[1:], ""]):
        if argument in MODULE_OPTION:
            return following

        for option in MODULE_OPTION:
            if argument.startswith(option):
                return argument[len(option):].lstrip("=")

    return DEFAULT_MODULE


def dry(arguments):
    return CHECK in flags(arguments, VALUED) or not CHANGES_NOTHING.isdisjoint(arguments)


def ansible_problem(name, arguments):
    if name == VAULT and OPENS_SECRETS.intersection(after_options(arguments)[:1]):
        return Block(VAULT_REASON)

    if name == PLAYBOOK and not dry(arguments):
        return Ask(APPLY_REASON)

    if name == AD_HOC and not dry(arguments) and module(arguments).removeprefix(BUILTIN) not in READ_ONLY_MODULES:
        return Ask(AD_HOC_REASON)

    return None


def script(command):
    """The script file a command runs, directly or through a shell, if any."""
    words = command.words
    if command.program in SHELLS or words[:1] and words[0] in SOURCE:
        words = after_options(command.arguments, SHELL_OPTIONS)

    if not words or "/" not in words[0] and not words[0].endswith(".sh"):
        return None

    path = os.path.join(command.folder, os.path.expanduser(words[0]))
    return path if os.path.isfile(path) else None


def read_script(path):
    try:
        with open(path, encoding="utf-8") as file:
            return file.read(SCRIPT_LIMIT)
    except (OSError, UnicodeDecodeError):
        return ""


def problems(text, cwd, depth=0):
    for command in commands(text, cwd):
        problem = ansible_problem(*ansible_call(command))
        if problem:
            yield problem

        path = script(command) if depth < SCRIPT_DEPTH else None
        for inner in problems(read_script(path), os.path.dirname(path), depth + 1) if path else ():
            named = SCRIPT_REASON.format(os.path.relpath(path, command.folder))
            yield Ask(named + inner) if isinstance(inner, Ask) else inner


def decision(text, cwd, can_ask):
    """The problem that decides, None when there is none. A refusal wins over a question."""
    found = list(problems(text, cwd))
    refused = [problem for problem in found if isinstance(problem, Block)]
    if refused or not found:
        return next(iter(refused), None)

    return found[0] if can_ask else Block(found[0] + CANNOT_ASK_REASON)


def main(argv):
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0

    if not isinstance(call, dict) or call.get("tool_name") not in SHELL_TOOLS:
        return 0

    tool_input = call.get("tool_input")
    text = str(tool_input.get("command", "")) if isinstance(tool_input, dict) else ""
    can_ask = SHELL_TOOLS[call["tool_name"]] and CANNOT_ASK not in argv
    problem = decision(text, str(call.get("cwd") or os.getcwd()), can_ask)
    if isinstance(problem, Block):
        print(f"Blocked: {problem}", file=sys.stderr)
        return BLOCKED

    if problem:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": problem,
        }}))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
