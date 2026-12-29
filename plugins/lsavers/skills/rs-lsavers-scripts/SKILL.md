---
name: rs-lsavers-scripts
description: Create, fix or change a personal script for everyday tasks on a Linux system and keep it in the life-savers repo. Use whenever the user asks to write, fix, change or remove a script, shell function or command of their own, such as one in ~/.local/bin, from any directory, even when they do not mention the repo. Not for scripts that belong to a project and not for throwaway scripts an agent writes for itself.
---

# Life saver scripts

If the project has `.agents/overrides/rs-lsavers-scripts.md`, read it first. Where it conflicts with this skill, it wins.

The repo is the source of truth, the system only links to it. A script is not done until the repo has it.

## Repo

`~/Projects/life-savers`. When missing, clone `https://github.com/Dariushek/life-savers.git` there. It is public.

```
install                         ./install picks scripts from a menu, ./install <name> ... by name
scripts/<name>/<name>           the script, executable, kebab-case, named as the command
scripts/<name>/autostart/       .desktop files for scripts started at login, @BIN@ stands for ~/.local/bin
scripts/<name>/config.example   its settings, only when it has any
README.md                       a table of scripts: name, what it does, usage, needed packages
```

The menu shows the first comment line of the script as its description, so keep it to one short sentence. Other files a script needs, such as a systemd unit, go into its directory too. `install` handles only what is listed here, so extend it for a new kind.

## Settings

Everything specific to one machine is set at install, never written in the repo: default paths, output directories, device and monitor names, resolutions, hosts, user names.

- `config.example` lists each setting as `NAME=value` with a comment above saying what it is. The value is a neutral default, or empty when there is none.
- `install` asks for each setting, offering the current value, else the default. It writes the answers to `${XDG_CONFIG_HOME:-$HOME/.config}/<name>/config` with mode 600 and quotes them safely. An empty answer to a setting without a default is asked again.
- Run again, `install` keeps the values set before and asks only for new settings. `--reconfigure` asks for all.
- The script reads that file at the start. When a setting is missing, it names it and says to run `install`. Arguments win over settings.
- Files `install` puts on the system hold placeholders in the repo instead of machine values.

`install` works for every script and knows none by name. Test a change to it with `HOME` set to a scratch directory.

## Scope

A script the current project uses or ships stays in that project. When it could be either, ask.

## Steps

1. **Update.** When the repo has an upstream branch, `git pull --ff-only`. If that fails, say so and carry on without touching the history.
2. **Find.** Look for the script in the repo, then on the system with `command -v` and in `~/.local/bin`.
   - Asked for a new one and a similar one exists: propose extending it.
   - Only on the system: copy it into the repo, take out private data and machine values as in step 4 and commit it before the fix, so the fix shows as a diff.
   - The system copy differs from the repo: show the difference and ask which one to keep.
3. **Write.** Edit the file in the repo.
   - Shebang, then a comment line with the purpose and one with the usage.
   - Bash unless the user or the task calls for something else.
   - Check for needed commands at the start and name the missing one.
   - Quote paths. Use `$HOME` and XDG variables, never a fixed home directory. Other machine values are settings.
   - Ask or offer a dry run before deleting or overwriting the user's files.
4. **Keep private data out.** No passwords, tokens, private host names, addresses or personal data, also in an imported script. Make them settings with an empty default. Clean an imported script before its first commit, and turn its machine values into settings.
5. **Test.** Run `shellcheck` when installed, then the script itself on sample data in a scratch directory. When a run would change the system, say what was not tested.
6. **Install.** `./install <name>` links the script into `~/.local/bin` and asks for its settings. It needs answers from the user: give them the command to run in a terminal, or ask for the values and pass them in. Secrets they always type themselves. For an imported script, offer the values it had. Replace a regular file there only once the repo has its content. Anything run by root is copied, never linked, since a link would let the user's account change what root runs. Give the user the `sudo` command.
7. **README.** Add or update the row of the script. Create the file when missing.
8. **Commit.** Only the files of this script, the README and `install` when it changed, with the `commit-message` skill. Leave other changes in the repo alone. Push only when asked.
9. **Report.** The command, how to call it and the commit hash.

To remove a script, delete its directory, link and README row, then commit. Ask before deleting its config.
