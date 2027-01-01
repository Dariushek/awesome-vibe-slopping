## Scratch files

- Save every file you make for your own work, such as helper scripts, intermediate results, logs, downloads and drafts, in `.agents/scratch/` at the root of the current project.
- Never save them in your tool's own folder, `/tmp` or the home directory, even when your tool names a scratch directory there. This rule wins.
- Before the first file, create `.agents/scratch/.gitignore` with the single line `*`, so git ignores the folder. Never commit anything from it.
- Use one subfolder per task, with a name that says what it is for.
- Leave the files there when done. The user deletes them.
- A skill that names another place for its files wins. Your tool's memory and settings stay where the tool keeps them.
- Outside a project, use your tool's scratch directory and tell the user the full path of anything worth keeping.
