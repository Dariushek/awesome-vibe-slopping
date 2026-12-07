## Ansible

- Use fully qualified module names, such as `ansible.builtin.copy`.
- Use `command` or `shell` only when no module does the job. Then set `changed_when`, or `creates` and `removes`.
- Every task is idempotent. A second run of the playbook reports no changes.
- Restart and reload services through handlers, never as a task of their own.
- A config file a service reads at start gets a `validate:` check before it lands, such as `sshd -t -f %s` or `visudo -cf %s`.
- A role's variables live in its `defaults/main.yml`, prefixed with the role name, such as `monitoring_retention`.
- Pin versions: collections in `requirements.yml`, container images by tag. Never `latest`.
- Use `become` only on the plays or tasks that need it.
- Set `no_log: true` on tasks that handle secrets.
- Each role has a `README.md`: what it does, its variables, the ports it opens and to whom, where it keeps data and how to check it works. Update it in the same commit as the role.
- Validation runs `yamllint`, `ansible-lint` and `ansible-playbook --syntax-check` before every commit.
