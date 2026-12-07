## Servers

- Never apply a playbook. Run it with `--check --diff` and show the result. Applying is the user's or CI's call.
- Ad hoc commands against hosts only read, such as the `ping` or `setup` modules.
- Before a change to SSH, sudo or the firewall, check it cannot lock the user out: new access is in place before old access goes. Say so in the report.
- Docker publishes ports past UFW. Bind container ports to `127.0.0.1` and expose a service only through a reverse proxy or a deliberate firewall rule.
- Secrets live in Ansible Vault or CI secrets. Never view, decrypt, print or commit them, and never read a vault password file.
