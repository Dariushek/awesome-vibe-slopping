#!/usr/bin/env python3
"""Keep agents to dry runs against servers and away from decrypted secrets.

Reads a shell tool call as JSON on standard input. A playbook run without check
mode and an ad hoc command that may change a host ask the user first, also when
a script the agent runs does it. Opening the vault is refused. Exit code 2 blocks the call and shows the message to the
agent. A decision printed as JSON asks the user. Agents that cannot ask, such as
Devin, are refused instead. Anything it cannot read is let through.
"""

import json
import os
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
# A script the agent runs is read too, so a wrapper such as deploy.sh asks like the playbook it runs.
SHELLS = {"sh", "bash", "dash", "zsh"}
SHELL_STRING = "c"  # the option, alone or in a cluster such as -lc
SOURCE = {"source", "."}
EVAL = "eval"
OPTION_WITH_VALUE = {"-o", "+o", "-O", "+O"}
GROUP = {"{", "}", "!"}
CHANGE_DIRECTORY = {"cd", "pushd"}
SCRIPT_LIMIT = 64 * 1024
SCRIPT_DEPTH = 2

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
SCRIPT_REASON = "The script {} runs ansible-playbook without --check. "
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

    return [part for part in split_outside_quotes("\n".join([command, *inner])) if part.strip()]


def split_outside_quotes(command):
    """Split at the operators of SEGMENT, except inside quotes, so `sh -c 'a && b'` stays whole."""
    parts, start, quote, index = [], 0, None, 0
    while index < len(command):
        char = command[index]
        if char == "\\" and quote != "'":
            index += 2
            continue

        if quote:
            quote = None if char == quote else quote
        elif char in "'\"":
            quote = char
        else:
            found = SEGMENT.match(command, index)
            if found:
                parts.append(command[start:index])
                index = start = found.end()
                continue

        index += 1

    parts.append(command[start:])
    return parts


def words(segment):
    try:
        tokens = shlex.split(segment)
    except ValueError:
        tokens = segment.split()

    # A subshell's parentheses stick to its first and last word, as in `(cd deploy && ./deploy.sh)`.
    if tokens:
        tokens[0], tokens[-1] = tokens[0].lstrip("("), tokens[-1].rstrip(")")
        tokens = [token for token in tokens if token]

    while tokens and tokens[0] in GROUP:
        tokens.pop(0)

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


def script(tokens, cwd):
    """The script file a command runs, directly or through a shell, if any."""
    if tokens and (program(tokens) in SHELLS or tokens[0] in SOURCE):
        tokens = tokens[1:]

    if not tokens or "/" not in tokens[0] and not tokens[0].endswith(".sh"):
        return None

    path = os.path.join(cwd, os.path.expanduser(tokens[0]))
    return path if os.path.isfile(path) else None


def shell_string(tokens):
    """The command a shell runs from its -c option, such as `bash -lc '...'`, if any."""
    if program(tokens) not in SHELLS:
        return None

    found, arguments = False, iter(tokens[1:])
    for token in arguments:
        if token in OPTION_WITH_VALUE:
            next(arguments, None)
        elif token[:1] in "-+" and not token.startswith("--"):
            found = found or token[0] == "-" and SHELL_STRING in token[1:]
        else:
            return token if found else None

    return None


def read_script(path):
    try:
        with open(path, encoding="utf-8") as file:
            return file.read(SCRIPT_LIMIT)
    except (OSError, UnicodeDecodeError):
        return ""


def check_command(command, cwd, depth=0):
    for segment in segments(command):
        tokens = words(segment)
        if program(tokens) in CHANGE_DIRECTORY and len(tokens) == 2:
            cwd = os.path.join(cwd, os.path.expanduser(tokens[1]))
            continue

        inner = shell_string(tokens)
        if inner is not None:
            check_command(inner, cwd, depth + 1)
            continue

        if program(tokens) == EVAL:
            check_command(" ".join(tokens[1:]), cwd, depth + 1)
            continue

        check_segment(tokens)
        path = script(tokens, cwd) if depth < SCRIPT_DEPTH else None
        if not path:
            continue

        try:
            check_command(read_script(path), os.path.dirname(path), depth + 1)
        except Ask as ask:
            raise Ask(SCRIPT_REASON.format(os.path.relpath(path, cwd)) + str(ask)) from ask


def check_segment(tokens):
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
    cwd = str(call.get("cwd") or os.getcwd())
    try:
        check_command(command, cwd)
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
