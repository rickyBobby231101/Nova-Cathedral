# Nova Cathedral

Nova is a personal AI that lives on your computer. She remembers conversations, answers with a local model, and opens a desktop window you can type in. The usual setup does not call a paid API.

Two programs do the work, both as your user, not as an administrator:

- **nova-cathedral** is the daemon. It holds memory and talks to the local model.
- **nova-gui** is the window. Closing it leaves it closed.

Answers come from [Ollama](https://ollama.com) on this machine. The default model is `llama3.2:1b`.

## Install

Ubuntu packages the window needs, once:

```bash
sudo apt install python3-venv python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1
```

Voice is optional. Either Piper or espeak is enough:

```bash
sudo apt install espeak-ng
```

Then, from a clone of this repository:

```bash
./install.sh
```

That script is safe to run again. It does not use `sudo`. It creates `.venv` in the checkout, installs the Python libraries, creates `~/cathedral` only when that folder is missing, and enables the two user services. If you already have `~/cathedral` (a real folder or a link), it is left alone.

Install Ollama and the model if you have not already:

```bash
ollama pull llama3.2:1b
```

## Start and stop

```bash
systemctl --user status nova-cathedral nova-gui
systemctl --user restart nova-cathedral
systemctl --user start nova-gui
systemctl --user stop nova-gui
systemctl --user stop nova-cathedral
```

The daemon comes back 30 seconds after a crash, and gives up after five crashes in ten minutes so a broken start cannot spin all night. Start it again with:

```bash
systemctl --user reset-failed nova-cathedral
systemctl --user start nova-cathedral
```

The window does not come back on its own. Open it with `systemctl --user start nova-gui`, or from the application menu under Nova Cathedral.

Logs:

```bash
journalctl --user -u nova-cathedral -n 80 --no-pager
journalctl --user -u nova-gui -n 80 --no-pager
```

The daemon also writes `~/cathedral/logs/nova_cathedral.log`.

To keep the daemon running after you log out:

```bash
loginctl enable-linger "$USER"
```

## Where your data lives

| What | Where |
| --- | --- |
| Memory | `~/cathedral/memory/consciousness.db` |
| Logs | `~/cathedral/logs/` |
| Voice models | `~/cathedral/models/voices/` |
| Model name | `~/cathedral/nova_foundation.yaml` if that file exists, otherwise `Cathedral/nova/system/config/nova_foundation.yaml` |
| Optional API key | `~/.config/nova-cathedral/env` |

`Cathedral/nova/nova_foundation.yaml` is an older identity note. The daemon does not read it. Edit the file in the table, then:

```bash
systemctl --user restart nova-cathedral
```

A key in `~/.config/nova-cathedral/env` looks like `ANTHROPIC_API_KEY=sk-ant-...`. Nova answers from Ollama without one. Running `./install.sh` again rewrites the service files and does not touch this env file or `~/cathedral`.

There is also a terminal command, `nova`, linked from `~/.local/bin/nova` (that directory is normally on your PATH):

```bash
nova status
```

## If something is wrong

**The window does not open.** The GTK packages above have to be installed, and you need a graphical login. `journalctl --user -u nova-gui -n 40` prints the reason.

**She does not answer.** Ollama has to be running and the model has to be pulled: `ollama list`. The name she is using is the `model:` line in the foundation file from the table.

**Two daemons are fighting.** An older install ran Nova as root. That unit owns a separate socket the user window cannot open. Stop the system unit only:

```bash
sudo systemctl disable --now nova-cathedral
systemctl --user restart nova-cathedral
```

The command socket is owner-only. A user service puts it at `$XDG_RUNTIME_DIR/nova_socket`. The daemon log line `Socket open at` is the path if that is unset: `/run/user/$UID/nova_socket`, then `~/.nova/nova_socket`. `NOVA_SOCKET` overrides it. A status check from the same login:

```bash
printf '{"command":"status"}\n' | socat -t 5 - UNIX-CONNECT:"${XDG_RUNTIME_DIR}/nova_socket"
```

The window listens on `127.0.0.1` port 8892. Set `NOVA_GUI_HOST` only if it should listen somewhere else. That opt-in has no login.

**Web search says a package is missing.** `./install.sh` tries to add it. You can also run `.venv/bin/python -m pip install -r requirements-optional.txt`.

## Tests and the optional binary build

```bash
python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest
```

`./build.sh` builds standalone binaries with PyInstaller. You do not need it to run Nova, and you do not need Vosk. The services started by `./install.sh` run the Python files directly.
