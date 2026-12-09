"""Owner-only socket, loopback GUI bind, and the path checks that were named
but not applied.

filesystem._safe_path used to resolve and return. The module docstring said
reads stay inside the home directory and writes outside ~/cathedral/ need
allow=True. Feed ingest said it reads from the feed directory. Neither check
ran. These tests pin the checks.
"""
import os
import socket
import stat
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULES_DIR = REPO_ROOT / "Cathedral" / "nova" / "modules"
if str(MODULES_DIR) not in sys.path:
    sys.path.insert(0, str(MODULES_DIR))

import filesystem
import nova_system
import socket_path


class TestSocketPath:
    def test_xdg_runtime_dir_wins(self, monkeypatch, tmp_path):
        monkeypatch.delenv("NOVA_SOCKET", raising=False)
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
        assert socket_path.nova_socket_path() == str(tmp_path / "nova_socket")

    def test_nova_socket_overrides_xdg(self, monkeypatch, tmp_path):
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "runtime"))
        monkeypatch.setenv("NOVA_SOCKET", str(tmp_path / "custom.sock"))
        assert socket_path.nova_socket_path() == str(tmp_path / "custom.sock")

    def test_fallback_is_under_home_when_there_is_no_runtime_dir(self, monkeypatch, tmp_path):
        monkeypatch.delenv("NOVA_SOCKET", raising=False)
        monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
        monkeypatch.setattr(socket_path, "_xdg_runtime_dir", lambda: None)
        monkeypatch.setattr(socket_path, "_home", lambda: tmp_path)
        assert socket_path.nova_socket_path() == str(tmp_path / ".nova" / "nova_socket")

    def test_created_fallback_dir_is_owner_only(self, monkeypatch, tmp_path):
        monkeypatch.setattr(socket_path, "_home", lambda: tmp_path)
        path = str(tmp_path / ".nova" / "nova_socket")
        socket_path.ensure_socket_parent(path)
        mode = stat.S_IMODE((tmp_path / ".nova").stat().st_mode)
        assert mode == 0o700

    def test_server_socket_is_owner_only_even_with_a_permissive_umask(self, tmp_path):
        old = os.umask(0)
        try:
            path = str(tmp_path / "nova_socket")
            sock = socket_path.open_server_socket(path)
            try:
                mode = stat.S_IMODE(os.lstat(path).st_mode)
                assert stat.S_ISSOCK(os.lstat(path).st_mode)
                assert mode == 0o600
            finally:
                sock.close()
        finally:
            os.umask(old)

    def test_a_stale_socket_is_replaced(self, tmp_path):
        path = str(tmp_path / "nova_socket")
        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(path)
        stale.close()
        sock = socket_path.open_server_socket(path)
        sock.close()
        assert stat.S_ISSOCK(os.lstat(path).st_mode)

    def test_a_regular_file_is_not_deleted(self, tmp_path):
        path = tmp_path / "nova_socket"
        path.write_text("not a socket")
        with pytest.raises(RuntimeError):
            socket_path.open_server_socket(str(path))
        assert path.read_text() == "not a socket"

    def test_a_symlink_is_unlinked_without_following_it(self, tmp_path):
        target = tmp_path / "keep.txt"
        target.write_text("keep")
        link = tmp_path / "nova_socket"
        link.symlink_to(target)
        sock = socket_path.open_server_socket(str(link))
        try:
            assert target.read_text() == "keep"
            assert stat.S_ISSOCK(os.lstat(link).st_mode)
            assert not os.path.islink(link)
        finally:
            sock.close()

    def test_legacy_socket_removal_does_not_follow_a_symlink(self, tmp_path, monkeypatch):
        target = tmp_path / "keep.txt"
        target.write_text("keep")
        legacy = tmp_path / "old_socket"
        legacy.symlink_to(target)
        monkeypatch.setenv("NOVA_SOCKET", str(tmp_path / "current"))
        assert socket_path.retire_legacy_socket(str(legacy)) is True
        assert target.read_text() == "keep"
        assert not legacy.exists()

    def test_legacy_removal_leaves_a_regular_file(self, tmp_path, monkeypatch):
        legacy = tmp_path / "old_socket"
        legacy.write_text("data")
        monkeypatch.setenv("NOVA_SOCKET", str(tmp_path / "current"))
        assert socket_path.retire_legacy_socket(str(legacy)) is False
        assert legacy.read_text() == "data"


class TestGuiBind:
    def test_default_is_loopback(self, monkeypatch):
        monkeypatch.delenv("NOVA_GUI_HOST", raising=False)
        assert socket_path.gui_bind_host() == "127.0.0.1"

    def test_blank_stays_on_loopback(self, monkeypatch):
        monkeypatch.setenv("NOVA_GUI_HOST", "   ")
        assert socket_path.gui_bind_host() == "127.0.0.1"

    def test_remote_bind_is_opt_in(self, monkeypatch):
        monkeypatch.setenv("NOVA_GUI_HOST", "0.0.0.0")
        assert socket_path.gui_bind_host() == "0.0.0.0"


class TestFilesystemBoundary:
    @pytest.fixture
    def home(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        cathedral = home / "cathedral"
        cathedral.mkdir(parents=True)
        monkeypatch.setattr(filesystem, "HOME", home)
        monkeypatch.setattr(filesystem, "CATHEDRAL", cathedral)
        return home

    def test_a_path_outside_home_is_refused(self, home, tmp_path):
        secret = tmp_path / "secret.txt"
        secret.write_text("nope")
        result = filesystem.read_file(str(secret))
        assert "error" in result
        assert "content" not in result

    def test_a_symlink_out_of_home_is_refused(self, home, tmp_path):
        secret = tmp_path / "secret.txt"
        secret.write_text("nope")
        link = home / "link.txt"
        link.symlink_to(secret)
        result = filesystem.read_file(str(link))
        assert "error" in result
        assert "content" not in result
        assert secret.read_text() == "nope"

    def test_a_file_inside_home_can_be_read(self, home):
        note = home / "note.txt"
        note.write_text("hello")
        result = filesystem.read_file(str(note))
        assert result["content"] == "hello"

    def test_writes_outside_cathedral_need_allow(self, home):
        target = home / "outside.txt"
        refused = filesystem.write_file(str(target), "x")
        assert "error" in refused
        assert not target.exists()
        allowed = filesystem.write_file(str(target), "x", allow=True)
        assert "error" not in allowed
        assert target.read_text() == "x"

    def test_allow_does_not_reach_outside_home(self, home, tmp_path):
        target = tmp_path / "escaped.txt"
        result = filesystem.write_file(str(target), "x", allow=True)
        assert "error" in result
        assert not target.exists()

    def test_writes_inside_cathedral_do_not_need_allow(self, home):
        target = home / "cathedral" / "note.txt"
        result = filesystem.write_file(str(target), "kept")
        assert "error" not in result
        assert target.read_text() == "kept"


class TestShellCwd:
    def test_a_cwd_outside_home_does_not_start_the_command(self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setattr(nova_system.Path, "home", lambda: home)
        marker = tmp_path / "ran"
        result = nova_system.shell_run(f"touch {marker}", cwd="/")
        assert result["ok"] is False
        assert {"ok", "stdout", "stderr", "returncode", "timed_out",
                "command", "duration"} <= set(result)
        assert not marker.exists()


class TestFeedAndLibrary:
    @pytest.mark.asyncio
    async def test_feed_ingest_stays_inside_the_feed_directory(self, nova, tmp_path):
        cath = tmp_path / "cathedral"
        feed = cath / "feed"
        feed.mkdir(parents=True)
        nova.cathedral_path = cath
        secret = tmp_path / "secret.txt"
        secret.write_text("this is long enough to be ingested as knowledge")
        direct = await nova._ingest_feed_file(secret)
        assert "error" in direct

        link = feed / "alias.txt"
        link.symlink_to(secret)
        via_link = await nova._ingest_feed_file(link)
        assert "error" in via_link
        assert secret.read_text().startswith("this is long enough")

    def test_code_library_paths_cannot_climb_out(self, nova, tmp_path):
        nova.cathedral_path = tmp_path / "cathedral"
        assert nova._path_in_library("../../etc/passwd") is None
        inside = nova._path_in_library("general/note.py")
        root = (tmp_path / "cathedral" / "code_library").resolve()
        assert inside is not None
        inside.relative_to(root)
