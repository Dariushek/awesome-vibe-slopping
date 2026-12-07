#!/usr/bin/env python3
"""Keep agents to dry runs against servers and away from decrypted secrets.

Reads a shell tool call as JSON on standard input. A playbook run without check
mode and an ad hoc command that may change a host ask the user first. Opening
the vault is refused. Exit code 2 blocks the call and shows the message to the
agent. A decision printed as JSON asks the user. Agents that cannot ask, such as
Devin, are refused instead. Anything it cannot read is let through.
"""

import json
import re
import shlex
import sys

BLOCKED = 2
SHELL_TOOLS = {"Bash": True, "exec": False}  # tool name: whether the agent can ask the user

PLAYBOOK, AD_HOC, VAULT = "ansible-playbook", "ansible", "ansible-vault"
# Words that run the command after them, such as `sudo` or `uv run`.
WRAPPERS = {"sudo", "env", "time", "nice", "nohup", "exec", "command", "uv", "uvx", "pipx", "poetry", "run"}
CHECK_MODE = re.compile(r"^(--check|-[a-zA-Z]*C[a-zA-Z]*)$")
CHANGES_NOTHING = {
    "--syntax-check", "--list-hosts", "--list-tasks", "--list-tags", "--help", "-h", "--version",
}
MODULE_OPTION = ("-m", "--module-name")
DEFAULT_MODULE = "command"
READ_ONLY_MODULES = {"ping", "setup", "gather_facts", "service_facts", "package_facts"}
BUILTIN = "ansible.builtin."
OPENS_SECRETS = {"view", "decrypt", "edit"}

HEREDOC_BODY = re.compile(r"(?<=<<)-?\s*[\"']?(\w+)[\"']?[^\n]*\n.*?^\s*\1$", re.DOTALL | re.MULTILINE)
SUBSTITUTION = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")
SEGMENT = re.compile(r"&&|\|\||[;|&\n]")
ASSIGNMENT = re.compile(r"^\w+=")

APPLY_REASON = (
    "This playbook run changes the servers. Agents run playbooks with --check --diff only; "
    "applying is the user's or CI's call."
)
AD_HOC_REASON = "This ad hoc command may change the hosts. Agents run read-only modules or --check only."
VAULT_REASON = (
    "Blocked: secrets stay encrypted. Never view, decrypt or edit the vault. "
    "Ask the user to change the secret."
)
CANNOT_ASK = " This agent cannot ask for approval here, so stop and ask the user to run it."


class Ask(Exception):
    """The user decides whether the call runs."""


class Block(Exception):
    """The call must not run."""


def segments(command):
    """Each simple command of a command line, commands inside $(...) included."""
    command = HEREDOC_BODY.sub("", command)
    inner = []
    while True:
        found = SUBSTITUTION.search(command)
        if not found:
            break

        inner.append(found.group(1) or found.group(2) or "")
        command = command[:found.start()] + " SUBSTITUTED " + command[found.end():]

    return [part for part in SEGMENT.split("\n".join([command, *inner])) if part.strip()]


def words(segment):
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()

    while tokens and (ASSIGNMENT.match(tokens[0]) or tokens[0] in WRAPPERS):
        tokens.pop(0)

    return tokens


def program(tokens):
    return tokens[0].rsplit("/", 1)[-1] if tokens else ""


def module(arguments):
    for index, argument in enumerate(arguments):
        if argument in MODULE_OPTION and index + 1 < len(arguments):
            return arguments[index + 1]

        if argument.startswith("--module-name="):
            return argument.split("=", 1)[1]

    return DEFAULT_MODULE


def dry(arguments):
    return any(CHECK_MODE.match(a) or a in CHANGES_NOTHING for a in arguments)


def check_segment(segment):
    tokens = words(segment)
    name, arguments = program(tokens), tokens[1:]
    if name == VAULT and arguments[:1] and arguments[0] in OPENS_SECRETS:
        raise Block(VAULT_REASON)

    if name == PLAYBOOK and not dry(arguments):
        raise Ask(APPLY_REASON)

    if name == AD_HOC and not dry(arguments) and module(arguments).removeprefix(BUILTIN) not in READ_ONLY_MODULES:
        raise Ask(AD_HOC_REASON)


def main():
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0

    if not isinstance(call, dict) or call.get("tool_name") not in SHELL_TOOLS:
        return 0

    can_ask = SHELL_TOOLS[call["tool_name"]]
    tool_input = call.get("tool_input")
    command = str(tool_input.get("command", "")) if isinstance(tool_input, dict) else ""
    try:
        for segment in segments(command):
            check_segment(segment)
    except Block as block:
        print(block, file=sys.stderr)
        return BLOCKED
    except Ask as ask:
        if not can_ask:
            print(f"Blocked: {ask}{CANNOT_ASK}", file=sys.stderr)
            return BLOCKED

        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": str(ask),
        }}))

    return 0


if __name__ == "__main__":
    sys.exit(main())
