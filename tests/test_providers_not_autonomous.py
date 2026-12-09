"""The provider registry stays out of unattended code.

Cloud seats spend money. The daemon's evolution loop and eyemoeba loop run
on a timer. If either could import this package, Nova would call paid APIs
without anyone asking.

The CLI and the desktop ensemble are the only importers under Cathedral/nova.
Both run because a person started them. The registry docstring names this file.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NOVA = REPO / "Cathedral" / "nova"

IMPORT_RE = re.compile(r"^\s*(?:import providers\b|from providers\b)", re.M)

# User-facing entry points. The GUI import is the ensemble a person starts
# from the window, not an autonomous loop.
ALLOWED = {
    "Cathedral/nova/cli/nova_cli.py",
    "Cathedral/nova/gui/nova_app.py",
}


def _importers():
    found = []
    for path in NOVA.rglob("*.py"):
        rel = path.relative_to(REPO).as_posix()
        if "/providers/" in f"/{rel}":
            continue
        if IMPORT_RE.search(path.read_text(encoding="utf-8")):
            found.append(rel)
    return sorted(found)


def test_only_user_facing_entry_points_import_providers():
    assert _importers() == sorted(ALLOWED)


def test_the_daemon_source_does_not_name_the_registry():
    src = (NOVA / "daemon" / "nova_cathedral_daemon.py").read_text(encoding="utf-8")
    assert "import providers" not in src
    assert "from providers" not in src


def test_autonomous_modules_do_not_import_providers():
    for name in ("evolution_engine.py", "dream.py", "weaver.py", "scribe.py",
                 "claude_bridge.py"):
        src = (NOVA / "modules" / name).read_text(encoding="utf-8")
        assert IMPORT_RE.search(src) is None, name
