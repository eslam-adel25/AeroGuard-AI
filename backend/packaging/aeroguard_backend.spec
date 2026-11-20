# -*- mode: python ; coding: utf-8 -*-
from importlib.util import find_spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata


BACKEND_ROOT = Path(SPECPATH).parent
REPOSITORY_ROOT = BACKEND_ROOT.parent
DESKTOP_EXCLUDED_MODULES = (
    "app.database.partition_test_data",
    "app.api.v1.desktop",
    "app.api.v1.owner",
    "app.api.v1.portal",
    "app.api.v1.signing",
    "app.api.v1.updates",
    "app.api.v1.users",
    "app.services.desktop_releases",
)

datas = [
    (str(BACKEND_ROOT / "models" / "yolov8n.pt"), "models"),
    (str(BACKEND_ROOT / "models" / "fire-smoke-yolov8n.pt"), "models"),
    (str(BACKEND_ROOT / "tools" / "go2rtc.exe"), "tools"),
    (str(BACKEND_ROOT / "config" / "go2rtc.yaml"), "config"),
    (str(REPOSITORY_ROOT / "alembic-local.ini"), "."),
]
LOCAL_ALEMBIC_ROOT = REPOSITORY_ROOT / "alembic_local"
datas.extend(
    (
        str(path),
        str(Path("alembic_local") / path.relative_to(LOCAL_ALEMBIC_ROOT).parent),
    )
    for path in LOCAL_ALEMBIC_ROOT.rglob("*")
    if path.is_file()
    and "__pycache__" not in path.parts
    and path.suffix not in {".pyc", ".pyo"}
)
binaries = []
hiddenimports = [
    module
    for module in collect_submodules("app")
    if all(
        module != excluded and not module.startswith(f"{excluded}.")
        for excluded in DESKTOP_EXCLUDED_MODULES
    )
]
hiddenimports.append("app.migrations.profile_config")

for package in ("torch", "torchvision", "cv2", "numpy", "matplotlib"):
    package_datas, package_binaries, package_hiddenimports = collect_all(package)
    datas.extend(package_datas)
    binaries.extend(package_binaries)
    hiddenimports.extend(package_hiddenimports)

for package in (
    "ultralytics",
    "alembic",
    "uvicorn",
    "websockets",
    "psycopg2",
):
    hiddenimports.extend(collect_submodules(package))

ultralytics_origin = find_spec("ultralytics")
if ultralytics_origin is None or ultralytics_origin.origin is None:
    raise RuntimeError("Ultralytics is not available in the active build environment")
ultralytics_cfg = Path(ultralytics_origin.origin).parent / "cfg"
datas.extend(
    (str(path), "ultralytics/cfg")
    for path in ultralytics_cfg.glob("*.yaml")
)

for package in (
    "alembic",
    "fastapi",
    "pydantic",
    "torch",
    "torchvision",
    "ultralytics",
):
    datas.extend(copy_metadata(package))

a = Analysis(
    [str(BACKEND_ROOT / "packaging" / "entrypoint.py")],
    pathex=[str(BACKEND_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[
        str(BACKEND_ROOT / "packaging" / "torch_numpy_source_loader.py")
    ],
    excludes=list(DESKTOP_EXCLUDED_MODULES),
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AeroGuardBackend",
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
    name="AeroGuardBackend",
)
