# Stale installers, archived 2026-12-09

These scripts and documents describe an older Nova. They copy files that are not in this tree, install under `/opt/nova` as root, and advertise a web UI on port 5000.

The install that matches the running system is `install.sh` at the repository root. It sets up a virtual environment and systemd user services. Data stays in `~/cathedral`.

Nothing in this folder is part of that install. `deploy_root.sh` and `docs/README.md` are kept here unchanged; an open pull request edits both of them in their old locations.
