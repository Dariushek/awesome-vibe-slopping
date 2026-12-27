## After edit

- Hooks run the project's formatters from `.agents/after-edit.json`: `edit` after each edit, `finish` when an agent or a subagent ends its turn.
- Commit what they change as it is, even in lines you did not write. Never undo it, and never tell a subagent to.
- In an agent without these hooks, run the `finish` commands yourself on the files you changed, before the last commit.
