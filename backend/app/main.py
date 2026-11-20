from fastapi import FastAPI
from sqlalchemy import func, text
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy.orm import sessionmaker
from .database.session import (
    Base,
    DATABASE_URL,
    SessionLocal,
    _ensure_schema_compatibility,
    create_profile_engine,
    engine,
    get_db,
)
from .core.security import validate_secret_configuration
from .core import runtime_paths
from .core.runtime_profile import RuntimeProfile, resolve_runtime_profile
from .models.runtime_models import bind_models
import logging
import os

get_upload_root = runtime_paths.get_upload_root

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

ai_engine = None


class _LazyGo2RTCService:
    def start(self):
        raise RuntimeError("go2rtc is available only in Local or Legacy runtime startup.")

    def __getattr__(self, name):
        from .services.go2rtc import go2rtc_service

        return getattr(go2rtc_service, name)


go2rtc_service = _LazyGo2RTCService()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "img-src 'self' data: https://fastapi.tiangolo.com; "
            "connect-src 'self' ws: wss:; "
            "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        return response


def _routers_for_profile(profile: RuntimeProfile):
    if profile is RuntimeProfile.CENTRAL:
        from .api.v1 import auth, desktop, owner, portal, signing, updates, users

        return (
            (auth.router, "/api/v1"),
            (desktop.router, "/api/v1"),
            (users.router, "/api/v1"),
            (owner.router, "/api/v1"),
            (portal.router, "/api/v1"),
            (signing.router, "/api/v1"),
            (updates.router, "/api/v1"),
        )
    if profile is RuntimeProfile.LOCAL:
        from .api.v1 import (
            ai,
            auth,
            cameras,
            local_license,
            reports,
            settings,
            uploads,
            websocket_api,
        )

        return (
            (auth.local_router, "/api/v1"),
            (local_license.router, "/api/v1"),
            (cameras.router, "/api/v1"),
            (reports.router, "/api/v1"),
            (settings.router, "/api/v1"),
            (websocket_api.router, ""),
            (ai.router, "/api/v1"),
            (uploads.router, ""),
        )

    from .api.v1 import ai, auth, cameras, desktop, owner, portal, reports, settings, signing, uploads, users, websocket_api

    return (
        (auth.router, "/api/v1"),
        (desktop.router, "/api/v1"),
        (users.router, "/api/v1"),
        (owner.router, "/api/v1"),
        (portal.router, "/api/v1"),
        (signing.router, "/api/v1"),
        (cameras.router, "/api/v1"),
        (reports.router, "/api/v1"),
        (settings.router, "/api/v1"),
        (websocket_api.router, ""),
        (ai.router, "/api/v1"),
        (uploads.router, ""),
    )


def _session_dependency(session_factory):
    def profile_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    return profile_get_db


def _add_common_middleware(app: FastAPI, profile: RuntimeProfile) -> None:
    app.add_middleware(SecurityHeadersMiddleware)
    if profile is RuntimeProfile.LOCAL:
        allowed_hosts = ["127.0.0.1", "localhost", "::1", "[::1]"]
        if (os.getenv("ENVIRONMENT") or "").strip().lower() not in {
            "production",
            "prod",
        }:
            allowed_hosts.append("testserver")
        allowed_hosts.extend(
            host.strip()
            for host in os.getenv("AEROGUARD_ALLOWED_HOSTS", "").split(",")
            if host.strip()
        )
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=sorted(set(allowed_hosts)),
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5174",
            "http://127.0.0.1:5174",
        ],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )


def _include_routers(app: FastAPI, routers) -> None:
    for router, prefix in routers:
        app.include_router(router, prefix=prefix)
        router_endpoints = {
            route.endpoint for route in getattr(router, "routes", []) if hasattr(route, "endpoint")
        }
        for route in app.router.routes:
            if getattr(route, "endpoint", None) in router_endpoints:
                route.original_router = router


def _set_openapi_runtime_profile(app: FastAPI, profile: RuntimeProfile) -> None:
    default_openapi = app.openapi

    def profile_openapi():
        schema = default_openapi()
        schema["info"]["x-aeroguard-runtime-profile"] = profile.value
        return schema

    app.openapi = profile_openapi


def _actual_database_name(connection, database_engine) -> str | None:
    if database_engine.dialect.name == "postgresql":
        return connection.scalar(text("SELECT current_database()"))
    return database_engine.url.database


def _register_runtime_readiness(
    app: FastAPI,
    profile: RuntimeProfile,
    database_engine,
    routers,
) -> None:
    required_local_routes = {
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/cameras/"),
        ("GET", "/api/v1/license/status"),
    }

    @app.get("/health/ready", include_in_schema=False)
    def runtime_readiness():
        from .services.desktop_authority import (
            DesktopAuthError,
            central_origin,
        )

        with database_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            database_name = _actual_database_name(connection, database_engine)

        try:
            central_identity_issuer = central_origin()
        except DesktopAuthError:
            central_identity_issuer = None

        available_routes = {
            (method, f"{prefix}{route.path}")
            for router, prefix in routers
            for route in router.routes
            for method in (getattr(route, "methods", None) or ())
        }
        api_routes_ready = (
            required_local_routes.issubset(available_routes)
            if profile is RuntimeProfile.LOCAL
            else any(path.startswith("/api/v1/") for _, path in available_routes)
        )
        return {
            "status": "ok",
            "runtime_profile": profile.value,
            "database_name": database_name,
            "api_routes_ready": api_routes_ready,
            "central_identity_issuer": central_identity_issuer,
        }


def _register_local_startup(app: FastAPI, session_factory, *, enabled: bool) -> None:
    @app.on_event("startup")
    def startup_event() -> None:
        global ai_engine
        validate_secret_configuration()
        if not enabled:
            return

        from .api.v1 import settings
        from .ai.processor import ai_engine as runtime_ai_engine
        from .core.runtime_paths import get_upload_root
        from .models.runtime_models import models_for_session
        from .services.camera_status import reconcile_orphaned_processing_statuses
        from .services.go2rtc import Go2RTCError, go2rtc_service
        from .services.local_camera_credentials import migrate_legacy_camera_urls
        from .services.local_runtime_notifications import subscribe

        ai_engine = runtime_ai_engine
        app.state.upload_root = get_upload_root()
        if ai_engine is not None:
            ai_engine.set_session_factory(session_factory)
            app.state.local_runtime_notification_handler = (
                ai_engine.handle_local_runtime_notification
            )
            subscribe(app.state.local_runtime_notification_handler)

        # Schema changes are applied only by an explicitly approved migration.
        with session_factory() as db:
            migrate_legacy_camera_urls(db)
            reconcile_orphaned_processing_statuses(db)
            models = models_for_session(db)

            db.query(models.RestrictedZone).filter(
                func.lower(models.RestrictedZone.zone_type) == "tripwire"
            ).update(
                {models.RestrictedZone.tripwire_requires_confirmation: True},
                synchronize_session=False,
            )
            db.commit()
            try:
                go2rtc_service.start()
            except Go2RTCError as exc:
                logger.error("go2rtc startup failed: %s", exc)
            else:
                rtsp_cameras = db.query(models.Camera).filter(
                    models.Camera.camera_type.in_(("LIVE", "NVR"))
                )
                for camera in rtsp_cameras:
                    try:
                        go2rtc_service.register_stream(
                            camera.camera_id,
                            camera.stream_url,
                        )
                    except Go2RTCError as exc:
                        logger.error(
                            "Could not register camera with go2rtc camera_id=%s error=%s",
                            camera.camera_id,
                            exc,
                        )
        settings.set_ai_processor(ai_engine)

    @app.on_event("shutdown")
    def shutdown_event() -> None:
        if enabled:
            from .services.local_runtime_notifications import unsubscribe
            from .services.go2rtc import go2rtc_service

            handler = getattr(app.state, "local_runtime_notification_handler", None)
            if handler is not None:
                unsubscribe(handler)
            if ai_engine is not None:
                ai_engine.close()
            go2rtc_service.stop()


def _build_profile_app(
    profile: RuntimeProfile,
    routers,
    *,
    database_engine=None,
    start_local_runtime: bool = True,
) -> FastAPI:
    owns_engine = database_engine is None
    active_engine = (
        create_profile_engine(profile)
        if owns_engine
        else database_engine
    )
    session_factory = sessionmaker(
        autocommit=False, autoflush=False, bind=active_engine
    )
    session_factory = bind_models(session_factory, profile.value)

    app = FastAPI(title="AeroGuard AI API")
    app.state.runtime_profile = profile.value
    app.state.database_engine = active_engine
    app.state.session_factory = session_factory
    app.state.owns_database_engine = owns_engine
    app.dependency_overrides[get_db] = _session_dependency(session_factory)
    _add_common_middleware(app, profile)
    _include_routers(app, routers)
    _register_runtime_readiness(app, profile, active_engine, routers)
    _set_openapi_runtime_profile(app, profile)
    _register_local_startup(
        app,
        session_factory,
        enabled=profile is RuntimeProfile.LOCAL and start_local_runtime,
    )

    if owns_engine:
        @app.on_event("shutdown")
        def dispose_profile_engine() -> None:
            active_engine.dispose()

    return app


def create_central_app(*, database_engine=None) -> FastAPI:
    return _build_profile_app(
        RuntimeProfile.CENTRAL,
        _routers_for_profile(RuntimeProfile.CENTRAL),
        database_engine=database_engine,
        start_local_runtime=False,
    )


def create_local_app(
    *,
    database_engine=None,
    start_local_runtime: bool = True,
) -> FastAPI:
    return _build_profile_app(
        RuntimeProfile.LOCAL,
        _routers_for_profile(RuntimeProfile.LOCAL),
        database_engine=database_engine,
        start_local_runtime=start_local_runtime,
    )


def create_legacy_compatibility_app(*, database_engine=None) -> FastAPI:
    profile = resolve_runtime_profile(
        {**os.environ, "AEROGUARD_RUNTIME_PROFILE": RuntimeProfile.LEGACY.value}
    )
    active_engine = engine if database_engine is None else database_engine
    if active_engine is None:
        if DATABASE_URL is None:
            raise RuntimeError("DATABASE_URL is required for the legacy profile.")
        raise RuntimeError("Legacy database engine is not configured.")

    session_factory = (
        SessionLocal
        if database_engine is None
        else sessionmaker(autocommit=False, autoflush=False, bind=database_engine)
    )
    session_factory = bind_models(session_factory, profile.value)
    app = FastAPI(title="AeroGuard AI API")
    app.state.runtime_profile = profile.value
    app.state.database_engine = active_engine
    app.state.session_factory = session_factory
    app.state.owns_database_engine = False
    _add_common_middleware(app, profile)
    app.dependency_overrides[get_db] = _session_dependency(session_factory)
    routers = _routers_for_profile(profile)
    _include_routers(app, routers)
    _register_runtime_readiness(app, profile, active_engine, routers)
    _set_openapi_runtime_profile(app, profile)

    @app.on_event("startup")
    def startup_legacy_compatibility() -> None:
        global ai_engine
        from .api.v1 import settings
        from .ai.processor import ai_engine as runtime_ai_engine
        from .core.runtime_paths import get_upload_root
        from .services.camera_status import reconcile_orphaned_processing_statuses
        from .services.go2rtc import Go2RTCError, go2rtc_service

        ai_engine = runtime_ai_engine
        app.state.upload_root = get_upload_root()
        validate_secret_configuration()
        Base.metadata.create_all(bind=active_engine)
        _ensure_schema_compatibility(active_engine)
        with session_factory() as db:
            reconcile_orphaned_processing_statuses(db)
            from .models.runtime_models import models_for_session

            models = models_for_session(db)

            db.query(models.RestrictedZone).filter(
                func.lower(models.RestrictedZone.zone_type) == "tripwire"
            ).update(
                {models.RestrictedZone.tripwire_requires_confirmation: True},
                synchronize_session=False,
            )
            db.commit()
            try:
                go2rtc_service.start()
            except Go2RTCError as exc:
                logger.error("go2rtc startup failed: %s", exc)
            else:
                for camera in db.query(models.Camera).filter(
                    models.Camera.camera_type.in_(("LIVE", "NVR"))
                ):
                    try:
                        go2rtc_service.register_stream(
                            camera.camera_id,
                            camera.stream_url,
                        )
                    except Go2RTCError as exc:
                        logger.error(
                            "Could not register camera with go2rtc camera_id=%s error=%s",
                            camera.camera_id,
                            exc,
                        )
        settings.set_ai_processor(ai_engine)

    @app.on_event("shutdown")
    def shutdown_event() -> None:
        from .services.go2rtc import go2rtc_service

        if ai_engine is not None:
            ai_engine.close()
        go2rtc_service.stop()

    return app


def create_app(
    profile: RuntimeProfile | str | None = None,
    *,
    database_engine=None,
    start_local_runtime: bool = True,
) -> FastAPI:
    if profile is None:
        selected_profile = resolve_runtime_profile()
    else:
        try:
            requested_profile = RuntimeProfile(profile)
        except ValueError as exc:
            raise RuntimeError("Unknown AeroGuard runtime profile.") from exc
        selected_profile = resolve_runtime_profile(
            {**os.environ, "AEROGUARD_RUNTIME_PROFILE": requested_profile.value}
        )

    if selected_profile is RuntimeProfile.CENTRAL:
        return create_central_app(database_engine=database_engine)
    if selected_profile is RuntimeProfile.LOCAL:
        return create_local_app(
            database_engine=database_engine,
            start_local_runtime=start_local_runtime,
        )
    return create_legacy_compatibility_app(database_engine=database_engine)


app = create_app()


def _resolve_bind_host() -> str:
    configured_host = (os.getenv("HOST") or "127.0.0.1").strip()
    if configured_host in {"", "0.0.0.0", "::", "[::]"}:
        return "127.0.0.1"
    return configured_host


def _resolve_api_port() -> int:
    return int(
        os.getenv("AEROGUARD_API_PORT")
        or os.getenv("PORT")
        or "8000"
    )


if __name__ == "__main__":
    import uvicorn

    host = _resolve_bind_host()
    port = _resolve_api_port()

    try:
        uvicorn.run(
            "app.main:app",
            host=host,
            port=port,
            reload=False,
        )
    except OSError as exc:
        if host != "127.0.0.1" and ("10013" in str(exc) or "permission" in str(exc).lower()):
            print(f"⚠️ Bind failed for {host}:{port}: {exc}. Retrying on 127.0.0.1.")
            uvicorn.run(
                "app.main:app",
                host="127.0.0.1",
                port=port,
                reload=False,
            )
        else:
            raise
