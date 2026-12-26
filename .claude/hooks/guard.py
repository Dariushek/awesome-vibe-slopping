#!/usr/bin/env python3
"""Refuse tool calls that would bypass, disable or quietly weaken the validation gate,
or quietly change the commands agent hooks run.

Usage: guard [--no-ask], with the tool call as JSON on standard input.

Exit code 2 blocks the call and shows the message to the agent. A decision
printed as JSON asks the user first. An agent that cannot ask, told by its tool
names or --no-ask, is refused instead. Anything it cannot read is let through.
"""

import fnmatch
import json
import os
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True  # no cache next to the hooks in the project

from shell_commands import commands, flags, git_call, reads_config

BLOCKED = 2
CANNOT_ASK = "--no-ask"
SHELL_TOOL, PATCH_TOOL = "Bash", "apply_patch"
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
# Other agents run the same hook under their own tool names. They cannot ask the user.
FOREIGN_TOOLS = {"exec": SHELL_TOOL, "edit": "Edit", "write": "Write", "notebook_edit": "NotebookEdit", PATCH_TOOL: PATCH_TOOL}
PATH_FIELDS = ("file_path", "notebook_path", "path", "target_file", "filename", "file")
CONTENT_FIELDS = ("content", "contents", "file_text", "text")
OLD_FIELDS = ("old_string", "old_str", "old_text")
NEW_FIELDS = ("new_string", "new_str", "new_text")

# What a guarded path holds.
HOOKS, SETTINGS, VALIDATION, AFTER_EDIT, GIT_CONFIG = "hooks", "settings", "validation", "after-edit", "git config"
HOOK_DIRS = ((".githooks",), (".claude", "hooks"), (".devin", "hooks"), (".codex", "hooks"))
GUARDED_FILES = {
    (".claude", "settings.json"): SETTINGS,
    (".claude", "settings.local.json"): SETTINGS,
    (".devin", "hooks.v1.json"): SETTINGS,
    (".codex", "hooks.json"): SETTINGS,
    (".agents", "validation.json"): VALIDATION,
    (".agents", "after-edit.json"): AFTER_EDIT,
    (".git", "config"): GIT_CONFIG,
}
# Removing or moving one of these takes guarded files along.
GUARDED_FOLDERS = {".claude": SETTINGS, ".devin": SETTINGS, ".codex": SETTINGS, ".agents": VALIDATION}
STAGES = ("commit", "push")
GUARD_COMMAND = re.compile(r"\.(claude|devin|codex)/hooks/guard(?![\w.-])")
GUARD_PLUGIN = "validation@"
HOOKS_OFF = "disableAllHooks"

HOOKS_PATH = "core.hookspath"
HOOKS_PATH_VALUES = ([".githooks"], [".githooks/"])
GIT_SETTINGS = "GIT_CONFIG"  # variables that set git options for one command
NO_VERIFY = "--no-verify"
NO_VERIFY_SHORTEST = len("--no-veri")  # git takes any unambiguous start of an option
SHORT_NO_VERIFY = {"commit", "am"}  # their -n means --no-verify
# Their arguments may hold any text without doing what it says.
SEARCHES = {"blame", "diff", "grep", "help", "log", "rev-list", "shortlog", "show", "whatchanged"}

CHANGES_EACH = {"chmod", "mv", "rm", "shred", "tee", "truncate", "unlink"}
TAKES_CONTENT = {"mv", "rm"}
CHANGES_LAST = {"cp", "install", "ln", "rsync"}
EDITS_IN_PLACE = {"perl": "Ee", "ruby": "e", "sed": "efl"}  # with -i. The letters take a value

PATCHED_FILE = re.compile(r"^\*\*\* (Add|Update|Delete) File: (.+?)[ \t\r]*$", re.MULTILINE)
MOVED_FILE = re.compile(r"^\*\*\* Move to: (.+?)[ \t\r]*$", re.MULTILINE)
HUNK = re.compile(r"^(?:@@|\*\*\*).*$", re.MULTILINE)

NO_VERIFY_REASON = (
    "--no-verify skips the validation hooks. Run the commit or push without it "
    "and fix what the hooks report."
)
HOOKS_PATH_REASON = (
    "core.hooksPath must stay on .githooks. Only `git config core.hooksPath .githooks` is allowed, "
    "and .git/config changes only through `git config`."
)
MANAGED_REASON = (
    ".githooks, .claude/hooks, .devin/hooks and .codex/hooks are managed by the harness. Change them in "
    "the harness repository and sync, never in the project."
)
SETTINGS_SHELL_REASON = (
    "Change the agent settings with the file editing tools, never from the shell, "
    "so the change can be checked."
)
GUARD_REASON = "This change would take the validation guard out of the settings or weaken it. It must stay as it is."
HOOKS_OFF_REASON = f"{HOOKS_OFF} would switch the validation guard off. It must stay on."
INVALID_SETTINGS_REASON = "This change would leave the settings as invalid JSON, which switches the guard off."
UNCHECKED_SETTINGS_REASON = "This change to the agent settings cannot be checked, so it is refused."
CANNOT_ASK_REASON = " This agent cannot ask for approval here, so stop and ask the user to make the change."
VALIDATION_UNCHECKED_REASON = "A change to the commands in .agents/ needs the user's approval."
VALIDATION_SHELL_REASON = (
    "This command may change .agents/validation.json or .agents/after-edit.json. Changing "
    "the commands they hold needs the user's approval."
)


class Block(str):
    """Why the call must not run."""


class Ask(str):
    """Why the user decides whether the call runs."""


# What a shell command that changes a guarded path gets.
SHELL_CHANGES = {
    HOOKS: Block(MANAGED_REASON),
    SETTINGS: Block(SETTINGS_SHELL_REASON),
    GIT_CONFIG: Block(HOOKS_PATH_REASON),
    VALIDATION: Ask(VALIDATION_SHELL_REASON),
    AFTER_EDIT: Ask(VALIDATION_SHELL_REASON),
}


def path_parts(path):
    return [part for part in re.split(r"[\\/]", os.path.normpath(path)) if part]


def covers(part, name):
    """Whether a part of a path, a shell pattern perhaps, names this file. A pattern needs its own leading dot."""
    return fnmatch.fnmatchcase(name, part) and (name[:1] != "." or part[:1] == ".")


def guarded(path, takes_content=False):
    """What a path holds that the gate depends on, None for any other file."""
    parts = path_parts(path)

    def holds(names, start):
        return len(parts[start:]) >= len(names) and all(map(covers, parts[start:], names))

    if any(holds(names, start) for names in HOOK_DIRS for start in range(len(parts))):
        return HOOKS

    files = (kind for names, kind in GUARDED_FILES.items() if len(parts) >= 2 and holds(names, len(parts) - 2))
    folders = (kind for name, kind in GUARDED_FOLDERS.items() if takes_content and parts and covers(parts[-1], name))
    return next(files, None) or next(folders, None)


def git_problems(command):
    subcommand, arguments, before = git_call(command)
    variables = command.assignments + (command.arguments if command.program == "export" else [])
    settings = before + [word for word in variables if word.startswith(GIT_SETTINGS)]
    if any(HOOKS_PATH in word.lower() for word in settings) or subcommand == "config" and not keeps_hooks_path(arguments):
        yield Block(HOOKS_PATH_REASON)

    skips = any(len(word) >= NO_VERIFY_SHORTEST and NO_VERIFY.startswith(word) for word in arguments)
    if skips and subcommand not in SEARCHES:
        yield Block(NO_VERIFY_REASON)

    if subcommand in SHORT_NO_VERIFY and "n" in flags(arguments, valued="CFcmt", attached="Su"):
        yield Block(NO_VERIFY_REASON)


def keeps_hooks_path(arguments):
    """Whether `git config` leaves core.hooksPath alone, reads it or sets it to .githooks."""
    names = [argument for argument in arguments if argument[:1] != "-"]
    names = names[1:] if names[:1] == ["set"] else names
    options = {argument for argument in arguments if argument[:1] == "-"}
    whole_section = "core" in names and any("-section" in argument for argument in arguments)
    if reads_config(arguments) or not whole_section and not any(HOOKS_PATH in name.lower() for name in names):
        return True

    return names[1:] in HOOKS_PATH_VALUES and options <= {"--local"}


def changed_paths(command):
    """Files a command writes, moves, deletes or edits in place."""
    program, arguments = command.program, command.arguments
    subcommand, rest, _ = git_call(command)
    if subcommand in CHANGES_EACH:
        program, arguments = subcommand, rest

    names = [argument for argument in arguments if argument[:1] != "-"]
    if program in CHANGES_EACH:
        return command.writes + names

    if program in CHANGES_LAST:
        return command.writes + names[-1:] + target_directories(arguments)

    if program in EDITS_IN_PLACE:
        return command.writes + edited_in_place(program, arguments)

    return command.writes + [word[len("of="):] for word in arguments if program == "dd" and word.startswith("of=")]


def edited_in_place(program, arguments):
    """Files sed and the like rewrite. Their script is no file, whichever way it is given."""
    letters = flags(arguments, valued=EDITS_IN_PLACE[program], attached="i")
    if "i" not in letters and not any(word.startswith("--in-place") for word in arguments):
        return []

    scripts = {value for option, value in zip(arguments, arguments[1:]) if option[:1] == "-" and option[-1:] in ("e", "E", "f")}
    names = [argument for argument in arguments if argument[:1] != "-" and argument not in scripts]
    given = scripts or any(word.startswith(("--expression=", "--file=")) for word in arguments)
    return names if given else names[1:]


def target_directories(arguments):
    option = "--target-directory"
    pairs = zip(arguments, arguments[1:])
    joined = [word.partition("=")[2] for word in arguments if word.startswith(f"{option}=")]
    return joined + [value for name, value in pairs if name in ("-t", option)]


def command_problems(text, cwd):
    for command in commands(text, cwd):
        yield from git_problems(command)
        if command.program == PATCH_TOOL:
            yield from patch_problems("\n".join(command.arguments + command.stdin), command.folder)

        takes_content = TAKES_CONTENT.intersection((command.program, git_call(command)[0]))
        for path in changed_paths(command):
            kind = guarded(os.path.join(command.folder, path), takes_content)
            if kind:
                yield SHELL_CHANGES[kind]


def patch_problems(text, cwd):
    for tool, tool_input in patch_calls(text):
        yield from file_problems(tool, tool_input, cwd, foreign=True)


def patch_calls(text):
    """A patch as the calls of the file tools that do the same."""
    headers = list(PATCHED_FILE.finditer(text))
    for header, following in zip(headers, [*headers[1:], None]):
        action, path = header.groups()
        body = text[header.end():following.start() if following else len(text)]
        moved = MOVED_FILE.search(body)
        if moved:
            yield "Edit", {"file_path": moved.group(1)}  # what it holds then is not looked at

        if moved or action == "Delete":
            yield "Write", {"file_path": path, "content": ""}
        elif action == "Add":
            yield "Write", {"file_path": path, "content": patch_side(body, "+")}
        else:
            hunks = [hunk.strip("\r\n") for hunk in HUNK.split(body) if hunk.strip("\r\n")]
            edits = [{"old_string": patch_side(h, " -"), "new_string": patch_side(h, " +")} for h in hunks]
            yield "MultiEdit", {"file_path": path, "edits": edits}


def patch_side(hunk, marks):
    """The lines before or after the change, by the marks they start with. An empty line is context."""
    return "\n".join(line[1:] for line in hunk.splitlines() if (line[:1] or " ") in marks)


def current_text(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def first(fields, names):
    return next((str(fields[name]) for name in names if fields.get(name) is not None), "")


def replaced(text, edit):
    old, new = first(edit, OLD_FIELDS), first(edit, NEW_FIELDS)
    if not old or old not in text:
        return None

    return text.replace(old, new) if edit.get("replace_all") else text.replace(old, new, 1)


def resulting_text(tool, tool_input, before):
    """The file as the call would leave it, None when the call would fail or cannot be told."""
    if tool == "Write":
        return first(tool_input, CONTENT_FIELDS) if any(f in tool_input for f in CONTENT_FIELDS) else None

    edits = tool_input.get("edits") if tool == "MultiEdit" else [tool_input]
    text = before
    for edit in edits or []:
        text = replaced(text, edit) if isinstance(edit, dict) else None
        if text is None:
            return None

    return text


def parsed(text):
    try:
        data = json.loads(text)
    except ValueError:
        return None

    return data if isinstance(data, dict) else None


def guard_places(settings):
    """Where the settings run the guard: its plugin, and its hook entries with their event and matcher."""
    enabled = settings.get("enabledPlugins")
    places = {name for name, on in enabled.items() if on and name.startswith(GUARD_PLUGIN)} if isinstance(enabled, dict) else set()
    hooks = settings.get("hooks", settings)
    for event, groups in hooks.items() if isinstance(hooks, dict) else ():
        for group in groups if isinstance(groups, list) else ():
            entries = group.get("hooks") if isinstance(group, dict) else None
            for entry in map(json.dumps, entries if isinstance(entries, list) else ()):
                if GUARD_COMMAND.search(entry):
                    places.add((event, str(group.get("matcher")), entry))

    return places


def settings_problems(before, after):
    settings = parsed(after)
    if settings is None:
        yield Block(INVALID_SETTINGS_REASON)
    elif settings.get(HOOKS_OFF):
        yield Block(HOOKS_OFF_REASON)
    elif guard_places(parsed(before) or {}) - guard_places(settings):
        yield Block(GUARD_REASON)


def stage_commands(text):
    config = parsed(text) or {}
    listed = [config[stage] for stage in STAGES if isinstance(config.get(stage), list)]
    return [entry if isinstance(entry, str) else json.dumps(entry) for entries in listed for entry in entries]


def validation_problems(before, after):
    kept = stage_commands(after)
    removed = [command for command in stage_commands(before) if command not in kept]
    if removed:
        yield Ask(f"This removes or changes validation commands, which needs your approval: {'; '.join(removed)}")


def after_edit_commands(text):
    try:
        config = json.loads(text)
    except ValueError:
        return None

    config = {"edit": config} if isinstance(config, list) else config
    if not isinstance(config, dict):
        return None

    return [f"{stage}: {c}" for stage, listed in config.items() if isinstance(listed, list) for c in listed]


def after_edit_problems(before, after):
    """An agent hook runs these commands unprompted, so any change to them is the user's call."""
    was = after_edit_commands(before) if before else []
    now = after_edit_commands(after)
    if now is None or now != was:
        added = [c for c in now or [] if c not in (was or [])]
        listed = "; ".join(added) if added else "the list"
        yield Ask(f"This changes the commands agent hooks run after edits, which needs your approval: {listed}")


def git_config_problems(before, after):
    def named(text):
        return [line.strip() for line in text.splitlines() if HOOKS_PATH.partition(".")[2] in line.lower()]

    if named(before) != named(after):
        yield Block(HOOKS_PATH_REASON)


CHECKS = {
    SETTINGS: settings_problems,
    VALIDATION: validation_problems,
    AFTER_EDIT: after_edit_problems,
    GIT_CONFIG: git_config_problems,
}


def file_problems(tool, tool_input, cwd, foreign):
    path = first(tool_input, PATH_FIELDS)
    kind = guarded(path) if path else None
    if kind == HOOKS:
        yield Block(MANAGED_REASON)

    if kind not in CHECKS:
        return

    before = current_text(os.path.join(cwd, path))
    after = resulting_text(tool, tool_input, before)
    if after is not None:
        yield from CHECKS[kind](before, after)
    elif foreign:
        # The input fields of other agents are not all known. What cannot be read is not let through.
        yield Block(UNCHECKED_SETTINGS_REASON) if kind in (SETTINGS, GIT_CONFIG) else Ask(VALIDATION_UNCHECKED_REASON)


def problems(call):
    name = call.get("tool_name")
    tool = FOREIGN_TOOLS.get(name, name)
    cwd = str(call.get("cwd") or "")
    tool_input = call.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    if tool == SHELL_TOOL:
        yield from command_problems(str(tool_input.get("command", "")), cwd)
    elif tool == PATCH_TOOL:
        # Agents name the field that holds the patch differently.
        yield from patch_problems("\n".join(str(value) for value in tool_input.values()), cwd)
    elif tool in FILE_TOOLS:
        yield from file_problems(tool, tool_input, cwd, foreign=name in FOREIGN_TOOLS)


def decision(call, can_ask):
    """The problem that decides, None when there is none. A refusal wins over a question."""
    found = list(problems(call))
    refused = [problem for problem in found if isinstance(problem, Block)]
    if refused or not found:
        return next(iter(refused), None)

    return found[0] if can_ask else Block(found[0] + CANNOT_ASK_REASON)


def main(argv):
    try:
        call = json.load(sys.stdin)
    except ValueError:
        return 0

    if not isinstance(call, dict):
        return 0

    problem = decision(call, can_ask=CANNOT_ASK not in argv and call.get("tool_name") not in FOREIGN_TOOLS)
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
