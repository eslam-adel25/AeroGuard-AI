import argparse
import os
import sys
from pathlib import Path


def _configure_data_root() -> None:
    if (os.getenv("AEROGUARD_DATA_DIR") or "").strip():
        return
    local_app_data = os.getenv("LOCALAPPDATA")
    if not local_app_data:
        raise RuntimeError(
            "LOCALAPPDATA or AEROGUARD_DATA_DIR is required for packaged runtime data"
        )
    os.environ["AEROGUARD_DATA_DIR"] = str(
        Path(local_app_data) / "AeroGuard"
    )


def _verify_runtime() -> None:
    import cv2
    import torch

    from app.ai.processor import ai_engine
    from app.core.runtime_paths import get_log_root, get_upload_root
    from app.main import app
    from app.services.go2rtc import go2rtc_service

    if torch.version.cuda is not None:
        raise RuntimeError("The packaged runtime is expected to use CPU-only PyTorch")
    if getattr(app.state, "runtime_profile", None) != "local":
        raise RuntimeError("The packaged runtime must use the Local profile")
    if ai_engine.model is None:
        raise RuntimeError("The general YOLO model did not load")
    if ai_engine.fire_smoke_model is None:
        raise RuntimeError("The fire/smoke YOLO model did not load")
    if not go2rtc_service.executable_path.is_file():
        raise FileNotFoundError(go2rtc_service.executable_path)
    if not go2rtc_service.config_path.is_file():
        raise FileNotFoundError(go2rtc_service.config_path)
    if app.openapi().get("info", {}).get("title") != "AeroGuard AI API":
        raise RuntimeError("FastAPI OpenAPI schema did not load")

    data_root = Path(os.environ["AEROGUARD_DATA_DIR"]).resolve()
    if getattr(sys, "frozen", False):
        install_root = Path(sys.executable).resolve().parent
        if data_root == install_root or install_root in data_root.parents:
            raise RuntimeError("Runtime customer data must be outside the install directory")

    print(f"torch={torch.__version__}; cuda={torch.version.cuda}")
    print(f"opencv={cv2.__version__}")
    print(f"general_model={ai_engine.model_path}")
    print(f"fire_smoke_model={ai_engine.fire_smoke_model_path}")
    print(f"go2rtc_executable={go2rtc_service.executable_path}")
    print(f"go2rtc_config={go2rtc_service.config_path}")
    print(f"upload_root={get_upload_root()}")
    print(f"log_root={get_log_root()}")
    print(f"openapi_title={app.title}")


def main() -> None:
    os.environ["AEROGUARD_RUNTIME_PROFILE"] = "local"
    if getattr(sys, "frozen", False):
        _configure_data_root()

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--runtime-check",
        action="store_true",
        help="load runtime libraries, both YOLO models, and check bundled assets",
    )
    parser.add_argument(
        "--initialize-local-schema",
        action="store_true",
        help="apply the Local Alembic baseline before serving a newly created database",
    )
    args = parser.parse_args()

    if args.runtime_check:
        _verify_runtime()
        return

    if args.initialize_local_schema:
        from alembic import command
        from alembic.config import Config

        config_path = (
            Path(sys._MEIPASS) / "alembic-local.ini"
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parents[2] / "alembic-local.ini"
        )
        if not config_path.is_file():
            raise FileNotFoundError(config_path)
        command.upgrade(Config(str(config_path)), "head")

    import uvicorn

    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("AEROGUARD_API_PORT") or os.getenv("PORT") or "8000")
    uvicorn.run("app.main:app", host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
