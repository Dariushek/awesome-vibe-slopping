"""Read a shell command line as the simple commands it runs.

Hooks judge those commands instead of searching the raw text, where an operator inside
quotes, a message naming a command or a wrapper such as `sudo -u deploy` would mislead them.

Every bundle whose hook reads shell commands carries its own copy, since one plugin cannot
reach into another. `bin/harness check` fails when the copies differ.
"""

import os
import re
from typing import NamedTuple

SUBSTITUTED = "$()"  # stands in a word for the output of a command inside it
MAX_DEPTH = 5  # shell strings inside shell strings

KEYWORDS = {"if", "then", "elif", "else", "fi", "while", "until", "do", "done", "{", "}", "!", "esac", "coproc"}
LISTS = {"for", "select"}  # `for name in ...` runs nothing itself, the commands follow `do`
FUNCTION = "function"
SHELLS = {"sh", "bash", "dash", "zsh", "ksh", "ash", "fish"}
SHELL_OPTIONS = ("-o", "+o", "-O", "+O", "--rcfile", "--init-file")
USER_SHELLS = {"su", "runuser"}
CHANGE_DIRECTORY = {"cd", "pushd"}
FIND_RUNS = {"-exec", "-execdir", "-ok", "-okdir"}
FIND_ENDS = {";", "+"}

GIT_VALUED = ("-C", "-c", "--attr-source", "--config-env", "--git-dir", "--namespace", "--work-tree")
CONFIG_READS = ("--get", "--list", "-l")
CONFIG_CHANGES = ("--add", "--edit", "--remove-section", "--rename-section", "--replace-all", "--unset", "-e")
CONFIG_WRITERS = {"edit", "remove-section", "rename-section", "set", "unset"}

ASSIGNMENT = re.compile(r"\w+(\[[^\]]*\])?\+?=")
DESCRIPTOR = re.compile(r"\d*-?")
READS = ("<", "<&")


class Wrapper(NamedTuple):
    """A program that runs the command after it."""

    valued: tuple = ()  # options that take the next word
    words: int = 0  # words before the command, such as a duration
    subcommands: tuple = ((),)  # one of these comes first, such as `tool run`


UV = (
    "-C -P -f -i -p --allow-insecure-host --cache-dir --color --config-file --config-setting --default-index --directory "
    "--env-file --exclude-newer --extra --extra-index-url --find-links --from --group --index --index-strategy "
    "--index-url --keyring-provider --link-mode --no-group --only-group --package --prerelease --project --python "
    "--refresh-package --reinstall-package --resolution --upgrade-package --with --with-editable --with-requirements"
)
WRAPPERS = {
    "builtin": Wrapper(),
    "command": Wrapper(),
    "doas": Wrapper(("-C", "-u")),
    "env": Wrapper(("-C", "-S", "-u", "--chdir", "--split-string", "--unset")),
    "exec": Wrapper(("-a",)),
    "flock": Wrapper(("-E", "-w", "--conflict-exit-code", "--timeout"), words=1),
    "hatch": Wrapper(("-e", "-p", "--env", "--project"), subcommands=(("run",),)),
    "ionice": Wrapper(("-P", "-c", "-n", "-p", "-u", "--class", "--classdata")),
    "nice": Wrapper(("-n", "--adjustment")),
    "nohup": Wrapper(),
    "pdm": Wrapper(("-p", "--project"), subcommands=(("run",),)),
    "pipenv": Wrapper(subcommands=(("run",),)),
    "pipx": Wrapper(("-i", "--index-url", "--pip-args", "--python", "--spec", "--with"), subcommands=(("run",),)),
    "poetry": Wrapper(("-C", "-P", "--directory", "--project"), subcommands=(("run",),)),
    "setsid": Wrapper(),
    "stdbuf": Wrapper(("-e", "-i", "-o", "--error", "--input", "--output")),
    "sudo": Wrapper((
        "-C", "-D", "-R", "-T", "-U", "-g", "-h", "-p", "-r", "-t", "-u", "--chdir", "--chroot", "--close-from",
        "--command-timeout", "--group", "--host", "--other-user", "--prompt", "--role", "--type", "--user",
    )),
    "time": Wrapper(("-f", "-o", "--format", "--output")),
    "timeout": Wrapper(("-k", "-s", "--kill-after", "--signal"), words=1),
    "uv": Wrapper(tuple(UV.split()), subcommands=(("run",), ("tool", "run"))),
    "uvx": Wrapper(tuple(UV.split())),
    "watch": Wrapper(("-n", "-q", "--equexit", "--interval")),
    "xargs": Wrapper((
        "-E", "-I", "-L", "-P", "-a", "-d", "-n", "-s", "--arg-file", "--delimiter", "--max-args", "--max-chars",
        "--max-procs", "--process-slot-var",
    )),
}


class Command:
    """One simple command, its words as the program gets them."""

    def __init__(self, scope=(), words=(), folder=""):
        self.words = list(words)
        self.assignments = []  # before the program, such as GIT_DIR=x
        self.writes = []  # files its output is redirected to
        self.stdin = []  # here-documents and here-strings
        self.folder = folder  # where it runs, seen from where the line starts
        self.scope = scope  # the subshells around it

    @property
    def program(self):
        return program_name(self.words[0]) if self.words else ""

    @property
    def arguments(self):
        return self.words[1:]


class Reader:
    """Splits a text into its commands, in the order they end. Substitutions end before their command."""

    PLAIN = re.compile(r"[^\s\\'\"$`<>;&|()]+")
    REDIRECT = re.compile(r"(?:\d+|\{\w+\})?(<<<|<<-|<<|<>|<&|&>>|&>|>>|>\||>&|<(?!\()|>(?!\())")
    OPERATOR = re.compile(r";;&|;;|;&|&&|\|\||\|&|[;&|\n]")
    NO_PARAMETERS = re.compile(r"\(\s*\)")

    def __init__(self, text, scope=()):
        self.text = text
        self.at = 0
        self.scope = scope
        self.subshells = 0
        self.found = []
        self.documents = []  # here-documents whose text starts on the next line

    def ahead(self, *starts):
        return self.text.startswith(starts, self.at)

    def read(self, parenthesis=False):
        """Read to the end of the text, or to the parenthesis that closes a subshell."""
        command, cases, pattern = Command(self.scope), 0, False
        while self.at < len(self.text):
            char = self.text[self.at]
            redirect = self.REDIRECT.match(self.text, self.at)
            operator = self.OPERATOR.match(self.text, self.at)
            if char != "\n" and char.isspace():
                self.at += 1
            elif self.ahead("\\\n"):
                self.at += 2
            elif char == "#":
                end = self.text.find("\n", self.at)
                self.at = len(self.text) if end == -1 else end
            elif char == ")":
                self.at += 1
                if parenthesis and not pattern:
                    break

                pattern = False
            elif char == "(" and pattern:
                self.at += 1
            elif char == "(":
                self.open(command)
            elif redirect:
                self.redirect(command, redirect)
            elif operator:
                self.at = operator.end()
                if operator.group() == "\n":
                    self.read_documents()

                if not pattern:
                    self.found.append(command)
                    command = Command(self.scope)
                    pattern = cases > 0 and operator.group().startswith((";;", ";&"))
            else:
                word = self.word()
                if word == "esac" and not command.words:
                    cases, pattern = max(cases - 1, 0), False
                elif not pattern:
                    command.words.append(word)

                if command.words[-1:] == ["[["] and only_keywords(command.words[:-1]):
                    self.skip_condition()
                elif command.words[-3:-2] == ["case"] and word == "in" and only_keywords(command.words[:-3]):
                    command, cases, pattern = Command(self.scope), cases + 1, True

        self.found.append(command)

    def subshell(self):
        """Read from an opening parenthesis to the one that closes it."""
        outer = self.scope
        self.at += 1
        self.subshells += 1
        self.scope = (*outer, self.subshells)
        self.read(parenthesis=True)
        self.scope = outer
        return SUBSTITUTED

    def open(self, command):
        parameters = self.NO_PARAMETERS.match(self.text, self.at)
        if command.words and parameters:
            command.words.clear()
            self.at = parameters.end()
        elif self.ahead("(("):
            self.at += 2
            self.skip_brackets(2)
        else:
            self.subshell()

    def skip_condition(self):
        """`[[ a < b && c ]]` holds no redirects and no commands besides substitutions."""
        while self.at < len(self.text):
            before = self.at
            if self.word() == "]]":
                break

            self.at += self.at == before

    def redirect(self, command, found):
        self.at = found.end()
        kind = found.group(1)
        while self.at < len(self.text) and self.text[self.at] in " \t":
            self.at += 1

        start = self.at
        target = self.word()
        if kind in ("<<", "<<-"):
            quoted = any(mark in self.text[start:self.at] for mark in "'\"\\")
            self.documents.append((command, target, kind == "<<-", quoted))
        elif kind == "<<<":
            command.stdin.append(target)
        elif kind not in READS and not (kind == ">&" and DESCRIPTOR.fullmatch(target)):
            command.writes.append(target)

    def read_documents(self):
        """Take the here-documents of the line that just ended out of the text."""
        waiting, self.documents = self.documents, []
        for command, end, indented, quoted in waiting:
            lines = []
            while self.at < len(self.text):
                stop = self.text.find("\n", self.at)
                stop = len(self.text) if stop == -1 else stop
                line = self.text[self.at:stop].rstrip("\r")
                self.at = stop + 1
                if (line.lstrip("\t") if indented else line) == end:
                    break

                lines.append(line)

            command.stdin.append("\n".join(lines))
            if not quoted:
                self.nested("\n".join(lines), Reader.skip_brackets)

    def nested(self, text, read=read):
        """Read a text of its own, such as the one between backticks."""
        self.subshells += 1
        inner = Reader(text, (*self.scope, self.subshells))
        read(inner)
        self.found += inner.found

    def word(self):
        parts = []
        while self.at < len(self.text):
            plain = self.PLAIN.match(self.text, self.at)
            char = self.text[self.at]
            if plain:
                parts.append(plain.group())
                self.at = plain.end()
            elif char == "\\":
                parts.append(self.text[self.at + 1:self.at + 2].strip("\n"))
                self.at += 2
            elif char == "'":
                parts.append(self.single_quoted())
            elif self.ahead("$'"):
                parts.append(self.ansi_quoted())
            elif self.ahead('"', '$"'):
                parts.append(self.double_quoted())
            elif char in "$`":
                parts.append(self.expansion())
            elif self.ahead("<(", ">("):
                self.at += 1
                parts.append(self.subshell())
            elif char == "(" and ASSIGNMENT.fullmatch("".join(parts)):
                start = self.at
                self.at += 1
                self.skip_brackets(1, quotes=True)
                parts.append(self.text[start:self.at])
            else:
                break

        return "".join(parts)

    def single_quoted(self):
        end = self.text.find("'", self.at + 1)
        end = len(self.text) if end == -1 else end
        inside = self.text[self.at + 1:end]
        self.at = end + 1
        return inside

    def ansi_quoted(self):
        found = re.compile(r"\$'((?:[^'\\]|\\.)*)'?", re.DOTALL).match(self.text, self.at)
        self.at = found.end()
        try:
            return found.group(1).encode("latin-1", "backslashreplace").decode("unicode_escape")
        except UnicodeDecodeError:
            return found.group(1)

    def double_quoted(self):
        parts = []
        self.at = self.text.index('"', self.at) + 1
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == '"':
                self.at += 1
                break

            if char == "\\":
                escaped = self.text[self.at + 1:self.at + 2]
                parts.append(escaped.strip("\n") if escaped in '$`"\\\n' else char + escaped)
                self.at += 2
            elif char in "$`":
                parts.append(self.expansion())
            else:
                parts.append(char)
                self.at += 1

        return "".join(parts)

    def expansion(self):
        """What a `$` or a backtick starts. A command's output is unknown, other text stays as written."""
        start = self.at
        if self.ahead("$(("):
            self.at += 3
            self.skip_brackets(2)
        elif self.ahead("$("):
            self.at += 1
            return self.subshell()
        elif self.ahead("${"):
            self.at += 2
            self.skip_brackets(1, "{", "}")
        elif self.ahead("`"):
            found = re.compile(r"`((?:[^`\\]|\\.)*)`?", re.DOTALL).match(self.text, start)
            self.at = found.end()
            self.nested(re.sub(r"\\([\\`$])", r"\1", found.group(1)))
            return SUBSTITUTED
        else:
            self.at += 1

        return self.text[start:self.at]

    def skip_brackets(self, depth=0, opening="(", closing=")", quotes=False):
        """Move past the bracket closing the open ones, or to the end of a plain text. Only substitutions are read."""
        endless = not depth
        while self.at < len(self.text) and (depth or endless):
            char = self.text[self.at]
            if char == "\\":
                self.at += 2
            elif char == "`" or self.ahead("$(", "${"):
                self.expansion()
            elif quotes and char == "'":
                self.single_quoted()
            elif quotes and char == '"':
                self.double_quoted()
            else:
                depth += 0 if endless else (char == opening) - (char == closing)
                self.at += 1


def commands(text, folder="", depth=0):
    """The commands a line runs, those in substitutions, subshells and shell strings included.

    Wrappers such as `sudo` or `uv run` are gone, so each command starts with the program that does the work.
    """
    reader = Reader(text)
    reader.read()
    folders = {(): folder}
    found = []
    for command in reader.found:
        around = (command.scope[:end] for end in range(len(command.scope), -1, -1))
        command.folder = folders[next(scope for scope in around if scope in folders)]
        unwrap(command)
        if command.program in CHANGE_DIRECTORY:
            folders[command.scope] = entered(command)

        found += opened(command, depth)

    return [command for command in found if command.words or command.writes or command.assignments]


def unwrap(command):
    """Leave the words that do the work: no keywords, assignments or wrappers."""
    words = command.words
    while words:
        if words[0] in KEYWORDS:
            words = words[1:]
        elif words[0] in LISTS:
            words = []
        elif words[0] == FUNCTION:
            words = words[2:]
        elif ASSIGNMENT.match(words[0]):
            command.assignments.append(words[0])
            words = words[1:]
        else:
            inner = wrapped(words)
            if inner is None:
                break

            words = inner

    command.words = words


def wrapped(words):
    """The command a wrapper runs, None when the first word is no wrapper."""
    name = program_name(words[0])
    wrapper = WRAPPERS.get(name)
    if not wrapper:
        return None

    if name == "command" and flags(words[1:2]) & {"v", "V"}:
        return []  # only prints where the program is

    rest = after_options(words[1:], wrapper.valued)
    for subcommand in wrapper.subcommands:
        if tuple(rest[:len(subcommand)]) == subcommand:
            return after_options(rest[len(subcommand):], wrapper.valued)[wrapper.words:]

    return None


def entered(command):
    """The folder after a `cd`. One that is not known until it runs keeps the old one."""
    target = next(iter(after_options(command.arguments)), "~")
    if "$" in target or target == "-":
        return command.folder

    return os.path.join(command.folder, os.path.expanduser(target))


def opened(command, depth):
    """The command, or what it hands to a shell in its place."""
    texts = shell_texts(command)
    if depth >= MAX_DEPTH:
        return [command]

    if texts:
        inner = [each for text in texts for each in commands(text, command.folder, depth + 1)]
        command.words = []
        return [*inner, command]

    inner = []
    for words in found_runs(command):
        each = Command(command.scope, words, command.folder)
        unwrap(each)
        inner += opened(each, depth + 1)

    return [*inner, command]


def shell_texts(command):
    """Texts a command runs as shell code: an option, its arguments or its standard input."""
    if command.program == "eval":
        return [" ".join(command.arguments)]

    if command.program in USER_SHELLS:
        words = command.arguments
        return [value for option, value in zip(words, words[1:]) if option in ("-c", "--command")]

    if command.program not in SHELLS:
        return []

    runs_string, arguments = False, iter(command.arguments)
    for argument in arguments:
        if argument in SHELL_OPTIONS:
            next(arguments, None)
        elif argument[:1] not in ("-", "+"):
            return [argument] if runs_string else []
        elif not argument.startswith("--"):
            runs_string = runs_string or argument[0] == "-" and "c" in argument

    return command.stdin


def found_runs(command):
    """Commands `find` runs on its matches."""
    words = command.arguments if command.program == "find" else []
    for start, word in enumerate(words, start=1):
        if word in FIND_RUNS:
            end = next((index for index in range(start, len(words)) if words[index] in FIND_ENDS), len(words))
            yield words[start:end]


def only_keywords(words):
    return all(word in KEYWORDS for word in words)


def program_name(word):
    return re.split(r"[\\/]", word)[-1].removesuffix(".exe")


def after_options(words, valued=()):
    """The words after leading options. Options in `valued` take the next word."""
    index = 0
    while index < len(words) and words[index][:1] == "-" and words[index] != "-":
        if words[index] == "--":
            return words[index + 1:]

        index += 2 if takes_next(words[index], valued) else 1

    return words[index:]


def takes_next(option, valued):
    if option.startswith("--"):
        return option in valued

    letter = next((index for index, char in enumerate(option) if index and f"-{char}" in valued), 0)
    return bool(letter) and letter == len(option) - 1


def flags(arguments, valued="", attached=""):
    """Letters of the short options, such as {"a", "n"} for `-an`.

    A letter in `valued` takes the rest of its word or the next word as its value, one in `attached` only the rest.
    """
    found = set()
    words = iter(arguments)
    for word in words:
        if word == "--":
            break

        if word[:1] != "-" or word[:2] == "--":
            continue

        for index, letter in enumerate(word[1:], start=2):
            found.add(letter)
            if letter in valued and index == len(word):
                next(words, None)

            if letter in valued or letter in attached:
                break

    return found


def git_call(command):
    """A git command's subcommand, its arguments and the options before them. Empty for other programs."""
    if command.program != "git":
        return "", [], []

    rest = after_options(command.arguments, GIT_VALUED)
    before = command.arguments[:len(command.arguments) - len(rest)]
    return (rest[0], rest[1:], before) if rest else ("", [], before)


def reads_config(arguments):
    """Whether `git config` with these arguments only reads."""
    options = [argument for argument in arguments if argument[:1] == "-"]
    names = [argument for argument in arguments if argument[:1] != "-"]
    if any(option.startswith(CONFIG_CHANGES) for option in options) or set(names[:1]) & CONFIG_WRITERS:
        return False

    lists = any(option.startswith(CONFIG_READS) for option in options)
    return lists or len(names) == 1 or names[:1] in (["get"], ["list"])
