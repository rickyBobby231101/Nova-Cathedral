# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec — Nova Cathedral Daemon
Produces: dist/nova-daemon/nova-daemon  (onedir, no UPX)

Vosk is optional. Speech-to-text is left out when libvosk.so is not installed.
The bundled foundation file is the one that names the Ollama model.
"""

from pathlib import Path

ROOT = Path(SPECPATH)
NOVA = ROOT / "Cathedral" / "nova"
FOUNDATION = NOVA / "system" / "config" / "nova_foundation.yaml"


def _vosk_dir():
    """Directory that contains libvosk.so, or None.

    The old spec required one fixed path under ~/.local and the build
    aborted when that file was absent. Speech-to-text is optional.
    """
    candidates = []
    try:
        import vosk
        candidates.append(Path(vosk.__file__).resolve().parent)
    except Exception:
        pass
    local_lib = Path.home() / ".local" / "lib"
    if local_lib.is_dir():
        candidates.extend(local_lib.glob("python3.*/site-packages/vosk"))
    try:
        import site
        extras = list(site.getsitepackages())
        extras.append(site.getusersitepackages())
        candidates.extend(Path(sp) / "vosk" for sp in extras)
    except Exception:
        pass
    seen = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen:
            continue
        seen.add(key)
        if (candidate / "libvosk.so").is_file():
            return candidate
    return None


VOSK_DIR = _vosk_dir()
vosk_binaries = []
vosk_datas = []
if VOSK_DIR is None:
    print("nova-daemon.spec: libvosk.so not found; speech-to-text will not be bundled")
else:
    vosk_binaries.append((str(VOSK_DIR / "libvosk.so"), "vosk"))
    for name in ("__init__.py", "vosk_cffi.py"):
        src = VOSK_DIR / name
        if src.is_file():
            vosk_datas.append((str(src), "vosk"))

if not FOUNDATION.is_file():
    raise SystemExit(f"missing foundation config: {FOUNDATION}")

a = Analysis(
    [str(NOVA / "daemon" / "nova_cathedral_daemon.py")],
    pathex=[
        str(NOVA / "modules"),
        str(NOVA / "plugins"),
        str(NOVA / "nuclear" / "memory"),
    ],
    binaries=vosk_binaries,
    datas=[
        # Frozen _NOVA_ROOT is the directory that contains the executable,
        # and the daemon reads system/config/nova_foundation.yaml from there.
        (str(FOUNDATION), "system/config"),
        *vosk_datas,
    ],
    hiddenimports=[
        "sqlite3",
        "urllib.request",
        "urllib.error",
        "hashlib",
        "asyncio",
        "yaml",
        "psutil",
        "psutil._pslinux",
        "psutil._common",
        "observer",
        "echo",
        "patch",
        "provenance",
        "canon",
        "evolution_engine",
        "code_sandbox",
        "filesystem",
        "voice",
        "web_search",
        "nova_self_builder",
        "nova_system",
        "weaver",
        "scribe",
        "dream",
        "chat_importer",
        "claude_bridge",
        "mega_brain_core",
        "oracle_module",
        "all_seeing_core",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PyQt6", "tkinter", "matplotlib", "numpy",
        "PIL", "cv2", "scipy",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="nova-daemon",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="nova-daemon",
)
