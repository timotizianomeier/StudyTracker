# -*- mode: python ; coding: utf-8 -*-
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(SPEC)))
sys.path.insert(0, ROOT)
import version  # noqa: E402

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=[
        "window_runner",
        "forms",
        "db",
        "config",
        "schedule_goals",
        "app_log",
        "version",
        "updater",
        "rumps",
        "AppKit",
        "Foundation",
        "objc",
        "PyObjCTools",
        "tkinter",
        "tkinter.ttk",
        "tkinter.messagebox",
        "tkinter.font",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "alembic",
        "sqlalchemy",
        "mako",
        "pytest",
        "matplotlib",
        "numpy",
        "pandas",
        "scipy",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=version.APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    # Set by build_dmg.sh.  PyInstaller fails if Python lacks this architecture.
    target_arch=os.environ.get("TARGET_ARCH") or None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=version.APP_NAME,
)

app = BUNDLE(
    coll,
    name=f"{version.APP_NAME}.app",
    icon=os.path.join(ROOT, "assets", "StudyTracker.icns"),
    bundle_identifier=version.BUNDLE_ID,
    info_plist={
        "CFBundleName": version.APP_NAME,
        "CFBundleDisplayName": version.APP_NAME,
        "CFBundleIdentifier": version.BUNDLE_ID,
        "CFBundleShortVersionString": version.APP_VERSION,
        "CFBundleVersion": version.APP_VERSION,
        "LSUIElement": True,
        "NSHighResolutionCapable": True,
        "NSAppleEventsUsageDescription": (
            "StudyTracker uses Apple Events to close blocked distracting apps "
            "during active focus sessions."
        ),
    },
)
