#!/usr/bin/env python3
"""Where Nova listens, and who is allowed to reach it.

The command socket used to live at /tmp/nova_socket mode 0777, so any local
user could send shell and file commands. It now lives in the per-user runtime
directory and is created mode 0600. The GUI's HTTP bridge binds to loopback
unless NOVA_GUI_HOST says otherwise.
"""

import os
import stat
import socket
from pathlib import Path


SOCKET_NAME = "nova_socket"
LEGACY_SOCKET = "/tmp/nova_socket"
SOCKET_MODE = 0o600


def _home() -> Path:
    return Path.home()


def _xdg_runtime_dir() -> str | None:
    """Per-user runtime dir, or None when this process has nowhere private to bind."""
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        return xdg
    run_user = f"/run/user/{os.getuid()}"
    if os.path.isdir(run_user) and os.access(run_user, os.W_OK):
        return run_user
    return None


def nova_socket_path() -> str:
    """Path of the daemon command socket.

    NOVA_SOCKET overrides everything, so a daemon and its clients can be
    pointed at one place. Otherwise $XDG_RUNTIME_DIR/nova_socket (or
    /run/user/$UID/nova_socket when the variable is unset but the directory
    exists). Last resort is ~/.nova/nova_socket, which is created mode 0700.
    """
    override = os.environ.get("NOVA_SOCKET", "").strip()
    if override:
        return override
    runtime = _xdg_runtime_dir()
    if runtime:
        return os.path.join(runtime, SOCKET_NAME)
    return str(_home() / ".nova" / SOCKET_NAME)


def gui_bind_host() -> str:
    """Address the GUI HTTP bridge binds.

    Loopback unless NOVA_GUI_HOST is set to something else (for example
    0.0.0.0 or a Tailscale address). A blank value stays on loopback.
    """
    raw = os.environ.get("NOVA_GUI_HOST", "").strip()
    return raw or "127.0.0.1"


def ensure_socket_parent(path: str) -> None:
    """Create the socket's parent when it is missing.

    A directory this process creates is mode 0700. An existing runtime
    directory (XDG_RUNTIME_DIR, /run/user/$UID) is left alone — systemd
    already made it owner-only, and chmod there is not ours to do.
    The ~/.nova fallback is tightened to 0700 even if it already existed.
    """
    parent = Path(path).parent
    created = not parent.exists()
    if created:
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fallback = _home() / ".nova"
    if not created and parent != fallback:
        return
    try:
        if parent.stat().st_uid == os.geteuid() or created:
            os.chmod(parent, 0o700)
    except OSError:
        if created:
            raise


def remove_stale_socket(path: str) -> None:
    """Remove a leftover socket so a new bind can use the name.

    lstat is used so a symlink is not followed. The link itself is removed
    and its target is left untouched. A regular file or directory is not
    deleted — startup must not destroy something that is not our socket.
    """
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode):
        os.unlink(path)
        return
    if not stat.S_ISSOCK(st.st_mode):
        raise RuntimeError(f"refusing to replace non-socket at {path}")
    if st.st_uid != os.geteuid() and os.geteuid() != 0:
        raise RuntimeError(
            f"refusing to remove socket owned by uid {st.st_uid} at {path}"
        )
    os.unlink(path)


def retire_legacy_socket(legacy: str = LEGACY_SOCKET) -> bool:
    """Unlink a socket we own at the old world-writable path.

    Only a socket or symlink owned by this user is removed. The current
    socket path is never touched, and a regular file at the legacy path
    is left in place.
    """
    if os.path.abspath(legacy) == os.path.abspath(nova_socket_path()):
        return False
    try:
        st = os.lstat(legacy)
    except FileNotFoundError:
        return False
    if not (stat.S_ISSOCK(st.st_mode) or stat.S_ISLNK(st.st_mode)):
        return False
    if st.st_uid != os.geteuid():
        return False
    os.unlink(legacy)
    return True


def open_server_socket(path: str | None = None) -> socket.socket:
    """Bind an owner-only Unix socket, replacing a stale socket at `path`.

    umask is tightened around bind so the inode is never created world-accessible,
    then chmod 0600 confirms it. If the mode cannot be made owner-only, the
    socket is removed and the call fails.
    """
    path = path or nova_socket_path()
    ensure_socket_parent(path)
    remove_stale_socket(path)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old_umask = os.umask(0o077)
    try:
        try:
            sock.bind(path)
        except Exception:
            sock.close()
            raise
    finally:
        os.umask(old_umask)
    try:
        os.chmod(path, SOCKET_MODE)
        mode = stat.S_IMODE(os.lstat(path).st_mode)
        if mode != SOCKET_MODE:
            raise RuntimeError(f"socket {path} is not owner-only (mode {mode:o})")
    except Exception:
        sock.close()
        try:
            os.unlink(path)
        except OSError:
            pass
        raise
    return sock
