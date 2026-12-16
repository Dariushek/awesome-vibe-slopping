#!/usr/bin/env python3
"""Refuse a pull request whose title or description carries AI attribution.

Reads a tool call as JSON on standard input: a shell command that creates or
edits a pull request, or a tool that does it directly. A description read from
a file is checked too. Exit code 2 blocks the call and shows the message to the
agent. Anything it cannot read is let through.
"""

import json
import re
import shlex
import sys
from pathlib import Path

BLOCKED = 2
SHELL_TOOLS = ("Bash", "exec")
PULL_REQUEST_TOOL = re.compile(r"pull_request", re.IGNORECASE)
TEXT_FIELDS = ("title", "body", "description")
# gh pr create/edit, glab mr create/update. Options may come between the words.
CREATES = re.compile(r"\b(gh\s+([^\s;&|]+\s+)*?pr\s+([^\s;&|]+\s+)*?(create|edit|new)|glab\s+([^\s;&|]+\s+)*?mr\s+([^\s;&|]+\s+)*?(create|update|new))\b")
BODY_FILE_OPTIONS = ("--body-file", "-F", "--description-file")
STDIN = "-"
FILE_LIMIT = 64 * 1024
ATTRIBUTION = (
    (re.compile(r"generated with", re.IGNORECASE), 'no "Generated with" line'),
    (re.compile(r"co-authored-by:", re.IGNORECASE), "no Co-Authored-By trailer"),
    (re.compile("\N{ROBOT FACE}"), "no robot emoji"),
)

REASON = "Pull requests carry no AI attribution: {}. Take it out of the title and description."


def body_files(command):
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()

    files = []
    for index, token in enumerate(tokens):
        name, _, value = token.partition("=")
        if name in BODY_FILE_OPTIONS and value:
            files.append(value)
        elif token in BODY_FILE_OPTIONS and index + 1 < len(tokens):
            files.append(tokens[index + 1])

    return [f for f in files if f != STDIN]


def read(path):
    try:
        with open(Path(path), encoding="utf-8") as file:
            return file.read(FILE_LIMIT)
    except (OSError, ValueError):
        return ""


def shell_text(command):
    """The command with any description file it names, when it opens or edits a pull request."""
    if not CREATES.search(command):
        return ""

    return "\n".join([command, *map(read, body_files(command))])


def tool_text(tool_input):
    return "\n".join(str(tool_input[f]) for f in TEXT_FIELDS if tool_input.get(f) is not None)


def problems(text):
    return [problem for pattern, problem in ATTRIBUTION if pattern.search(text)]


def main():
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0

    if not isinstance(call, dict):
        return 0

    name = str(call.get("tool_name", ""))
    tool_input = call.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if name in SHELL_TOOLS:
        text = shell_text(str(tool_input.get("command", "")))
    elif PULL_REQUEST_TOOL.search(name):
        text = tool_text(tool_input)
    else:
        return 0

    found = problems(text)
    if found:
        print(f"Blocked: {REASON.format(', '.join(found))}", file=sys.stderr)
        return BLOCKED

    return 0


if __name__ == "__main__":
    sys.exit(main())
