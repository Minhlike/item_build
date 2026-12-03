# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent

a = Analysis(
    [str(ROOT / "packaging" / "desktop_app.py")],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=[
        (str(ROOT / "knowledge" / "VERSION.json"), "knowledge"),
        (str(ROOT / "packs"), "packs"),
        (str(ROOT / "packaging" / "thane_icon.ico"), "packaging"),
        (str(ROOT / "packaging" / "assets"), "packaging/assets"),
        (str(ROOT / "src" / "item_build" / "engine" / "data"), "item_build/engine/data"),
    ],
    hiddenimports=[
        "pydantic",
        "pydantic_core",
        "rapidfuzz",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch",
        "lightgbm",
        "catboost",
        "sklearn",
        "scikit-learn",
        "scipy",
        "pandas",
        "matplotlib",
        "pytest",
        "tiktoken",
        "httpx",
        "PIL",
        "Pillow",
        "IPython",
        "jupyter",
        "notebook",
        "cv2",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Thane Intelligence Engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "packaging" / "thane_icon.ico"),
)
