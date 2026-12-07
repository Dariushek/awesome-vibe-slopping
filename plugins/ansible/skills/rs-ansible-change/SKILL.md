---
name: rs-ansible-change
description: Add or change an Ansible role or playbook, with the role README written first as its spec, a dry run against the servers and no apply. Use when the user asks to set up, change or remove something on a server managed with Ansible.
---

# Ansible change

If the project has `.agents/overrides/rs-ansible-change.md`, read it first. Where it conflicts with this skill, it wins.

The role README is the spec. It is written before the role and stays as its documentation.

## Steps

1. **Context.** Read the project's AGENTS.md, the inventory, the playbooks and the roles the change touches, with their README files.
2. **Spec.** For a new role, or a change in what a role does, write or update `roles/<role>/README.md` from the template below. Mark what you cannot decide as `???` and ask about it in one round of at most five questions. Show the README and wait for the user's OK. For a fix that changes no behavior, say in chat what changes on the server and what stays.
3. **Implement.** Write the role by the Ansible rules. Wire it into the playbook.
4. **Gate.** Run `.githooks/validate commit` and fix what it reports.
5. **Dry run.** Run `ansible-playbook <playbook> --check --diff`, limited with `--limit` or `--tags` where that fits. Tasks that depend on an earlier change, such as starting a service from a package not yet installed, may fail in check mode. Name them, never hide them. Without access to the hosts, say so and skip this step.
6. **Report.** List what would change on each host. Call out restarts, downtime, open ports and changes to SSH, sudo or the firewall.
7. **Commit.** Commit when the user approves. The README goes in the same commit. Pushing or applying is the user's call.
8. **Confirm.** When the user says it was applied, run the dry run again. No changes means the role is idempotent and applied. Check each item under `Check` in the README with read-only commands.

## Role README template

```markdown
# <role>

One sentence: what it sets up and why.

## What it does

- What gets installed, configured or started.

## Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| <role>_retention | 30d | How long metrics are kept |

## Exposure

| Port | Bound to | Reachable from | Purpose |
|------|----------|----------------|---------|
| 3000 | 127.0.0.1 | reverse proxy | Grafana UI |

## Data

Where it keeps state, how big it grows and how it is backed up.

## Secrets

Which ones it needs and where they come from. Names only.

## Check

- How to see it works, such as a URL that answers or a command that shows a target up.

## Out of scope

What this role deliberately does not do.
```

Drop sections that do not apply.
