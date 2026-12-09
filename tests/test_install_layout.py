"""The install path matches the user services Nova actually runs under.

These checks stay on files and on install.sh's test overrides. They do not
start systemd or talk to Ollama.
"""
import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_runtime_requirements_name_the_libraries_the_daemon_imports():
    text = (REPO / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "pyyaml" in text
    assert "psutil" in text
    optional = (REPO / "requirements-optional.txt").read_text(encoding="utf-8").lower()
    assert "duckduckgo-search" in optional
    assert "beautifulsoup4" in optional


def test_gitignore_does_not_blanket_ignore_units_or_json():
    patterns = []
    for line in (REPO / ".gitignore").read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            patterns.append(stripped)
    for broad in ("*.json", "*.service", "*.desktop"):
        assert broad not in patterns
    assert "Cathedral/cathedral/" in patterns


def test_dangling_checkout_symlink_is_gone():
    link = REPO / "cathedral"
    assert not link.is_symlink()
    assert not link.exists()


def test_pypi_workflow_is_gone_and_tests_workflow_exists():
    workflows = REPO / ".github" / "workflows"
    assert not (workflows / "python-publish.yml").exists()
    text = (workflows / "tests.yml").read_text(encoding="utf-8")
    assert "pytest" in text
    assert "pypi" not in text.lower()


def test_stale_installers_live_in_the_archive():
    assert not (REPO / "Cathedral" / "nova" / "system" / "scripts").exists()
    assert not (REPO / "Cathedral" / "nova" / "system" / "docs").exists()
    assert not (REPO / "Cathedral" / "nova" / "system" / "nova-cathedral-root.service").exists()
    assert not (REPO / "Cathedral" / "nova" / "system" / "deploy_root.sh").exists()
    assert not (REPO / "Cathedral" / "nova" / "system" / "install-services.sh").exists()
    archived = REPO / "_archive" / "stale_installers_20261209"
    scripts = list((archived / "system" / "scripts").glob("*.sh"))
    assert len(scripts) == 17
    assert (archived / "system" / "nova-cathedral-root.service").is_file()
    assert (archived / "system" / "deploy_root.sh").is_file()
    assert (archived / "system" / "docs" / "requirements.txt").is_file()
    assert (archived / "nova_launch.sh").is_file()


def test_daemon_spec_bundles_the_model_config_and_does_not_require_vosk():
    spec = (REPO / "nova-daemon.spec").read_text(encoding="utf-8")
    assert 'NOVA / "system" / "config" / "nova_foundation.yaml"' in spec
    assert "libvosk.so" in spec
    assert ".is_file()" in spec
    for gone in ("echo_module", "consciousness_plugins", "real_claude_bridge",
                 "nova_memory"):
        assert gone not in spec
    foundation = (REPO / "Cathedral" / "nova" / "system" / "config"
                  / "nova_foundation.yaml")
    assert "llama3.2:1b" in foundation.read_text(encoding="utf-8")

    captured = {}

    def Analysis(*_args, **kwargs):
        captured["kwargs"] = kwargs
        return type("A", (), {"pure": [], "scripts": [], "binaries": [], "datas": []})()

    globals_ = {
        "SPECPATH": str(REPO),
        "Analysis": Analysis,
        "PYZ": lambda *a, **k: object(),
        "EXE": lambda *a, **k: object(),
        "COLLECT": lambda *a, **k: object(),
    }
    exec(compile(spec, str(REPO / "nova-daemon.spec"), "exec"), globals_)
    datas = captured["kwargs"]["datas"]
    bundled = [item for item in datas if str(item[0]).endswith("nova_foundation.yaml")]
    assert bundled == [(str(foundation), "system/config")]
    # Missing libvosk.so must not abort the spec. When it is present, it is
    # the only extra binary.
    for binary, _dest in captured["kwargs"]["binaries"]:
        assert "libvosk.so" in binary
    hidden = captured["kwargs"]["hiddenimports"]
    for gone in ("echo_module", "consciousness_plugins", "real_claude_bridge",
                 "nova_memory"):
        assert gone not in hidden
    assert "observer" in hidden
    assert "echo" in hidden


def test_install_sh_writes_user_units_without_sudo_and_is_idempotent(tmp_path):
    script = (REPO / "install.sh").read_text(encoding="utf-8")
    for line in script.splitlines():
        code = line.split("#", 1)[0]
        # Printed hints may show an apt command. The script must not run it.
        assert "sudo" not in code.split('"', 1)[0]

    unit_dir = tmp_path / "systemd"
    config_dir = tmp_path / "config"
    bin_dir = tmp_path / "bin"
    app_dir = tmp_path / "applications"
    env = os.environ.copy()
    env.update({
        "NOVA_INSTALL_SKIP_VENV": "1",
        "NOVA_INSTALL_SKIP_SYSTEMCTL": "1",
        "NOVA_INSTALL_SKIP_DATA": "1",
        "NOVA_SYSTEMD_USER_DIR": str(unit_dir),
        "NOVA_CONFIG_DIR": str(config_dir),
        "NOVA_BIN_DIR": str(bin_dir),
        "NOVA_APPLICATIONS_DIR": str(app_dir),
    })

    def run():
        result = subprocess.run(
            ["bash", str(REPO / "install.sh")],
            cwd=REPO,
            env=env,
            check=False,
            text=True,
            capture_output=True,
        )
        assert result.returncode == 0, result.stderr + result.stdout

    run()
    daemon = (unit_dir / "nova-cathedral.service").read_text(encoding="utf-8")
    gui = (unit_dir / "nova-gui.service").read_text(encoding="utf-8")
    assert "RestartSec=30" in daemon
    assert "Nice=10" in daemon
    assert "Restart=always" in daemon
    assert "nova_cathedral_daemon.py" in daemon
    assert "/.venv/bin/python" in daemon
    assert "Restart=no" in gui
    assert "Restart=always" not in gui
    assert "Nice=10" in gui
    assert "nova_app.py" in gui
    assert "@NOVA_ROOT@" not in daemon
    assert "@NOVA_PYTHON@" not in gui
    desktop = (app_dir / "nova-cathedral.desktop").read_text(encoding="utf-8")
    assert "nova_app.py" in desktop
    assert (bin_dir / "nova").is_symlink()

    env_file = config_dir / "env"
    env_file.write_text("ANTHROPIC_API_KEY=keep-me\n", encoding="utf-8")
    first_daemon = daemon
    run()
    assert (unit_dir / "nova-cathedral.service").read_text(encoding="utf-8") == first_daemon
    assert env_file.read_text(encoding="utf-8") == "ANTHROPIC_API_KEY=keep-me\n"
