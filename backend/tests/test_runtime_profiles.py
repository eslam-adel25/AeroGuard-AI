import json
import os
from types import SimpleNamespace

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from app.database import session as database_session
from app.core.runtime_profile import (
    RuntimeProfile,
    load_profile_environment,
    resolve_database_url,
    resolve_runtime_profile,
)
from app.database.session import get_db
from app.api.v1 import auth, desktop as desktop_api, portal, uploads, websocket_api
from app.main import (
    _actual_database_name,
    create_central_app,
    create_legacy_compatibility_app,
    create_local_app,
    create_app,
)


@pytest.fixture
def isolated_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    yield engine
    engine.dispose()


def _http_routes(app):
    return {
        (method.upper(), path)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }


def _included_routers(app):
    return [
        route.original_router
        for route in app.router.routes
        if hasattr(route, "original_router")
    ]


def test_central_dotenv_does_not_load_or_keep_other_database_urls(
    tmp_path, monkeypatch
):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DATABASE_URL=postgresql://legacy-from-file/aeroguard_db\n"
        "AEROGUARD_CENTRAL_DATABASE_URL=postgresql://wrong-from-file/other\n"
        "AEROGUARD_LOCAL_DATABASE_URL=postgresql://local-from-file/aeroguard_local\n"
        "AEROGUARD_TEST_SETTING=loaded\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", "central")
    monkeypatch.setenv("DATABASE_URL", "postgresql://legacy-from-process/aeroguard_db")
    monkeypatch.setenv(
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "postgresql://approved-process/aeroguard_central_test",
    )
    monkeypatch.setenv(
        "AEROGUARD_LOCAL_DATABASE_URL",
        "postgresql://local-from-process/aeroguard_local",
    )
    monkeypatch.delenv("AEROGUARD_TEST_SETTING", raising=False)

    load_profile_environment(env_file)

    assert "DATABASE_URL" not in os.environ
    assert os.environ["AEROGUARD_CENTRAL_DATABASE_URL"].endswith(
        "/aeroguard_central_test"
    )
    assert "AEROGUARD_LOCAL_DATABASE_URL" not in os.environ
    assert os.environ["AEROGUARD_TEST_SETTING"] == "loaded"


def test_legacy_dotenv_still_loads_its_database_url_only(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DATABASE_URL=postgresql://legacy-from-file/aeroguard_db\n"
        "AEROGUARD_CENTRAL_DATABASE_URL=postgresql://central-from-file/aeroguard_central_test\n"
        "AEROGUARD_LOCAL_DATABASE_URL=postgresql://local-from-file/aeroguard_local\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", "legacy")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv(
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "postgresql://central-from-process/aeroguard_central_test",
    )
    monkeypatch.setenv(
        "AEROGUARD_LOCAL_DATABASE_URL",
        "postgresql://local-from-process/aeroguard_local",
    )

    load_profile_environment(env_file)

    assert os.environ["DATABASE_URL"].endswith("/aeroguard_db")
    assert "AEROGUARD_CENTRAL_DATABASE_URL" not in os.environ
    assert "AEROGUARD_LOCAL_DATABASE_URL" not in os.environ


def test_postgres_readiness_reports_the_connected_database_name():
    class Connection:
        def scalar(self, statement):
            assert str(statement) == "SELECT current_database()"
            return "aeroguard_central_test"

    engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        url=SimpleNamespace(database="different-configured-name"),
    )
    assert _actual_database_name(Connection(), engine) == "aeroguard_central_test"
def test_central_profile_mounts_identity_and_owner_routes_only(isolated_engine):
    app = create_central_app(database_engine=isolated_engine)
    routes = _http_routes(app)

    assert ("POST", "/api/v1/auth/register") in routes
    assert ("POST", "/api/v1/auth/login") in routes
    assert ("GET", "/api/v1/owner/customers") in routes
    assert ("POST", "/api/v1/owner/customers/{customer_profile_id}/activate") in routes
    assert ("GET", "/api/v1/portal/account") in routes
    assert ("GET", "/api/v1/.well-known/jwks.json") in routes
    assert ("POST", "/api/v1/owner/signing-keys/rotate") in routes
    assert not any(path.startswith("/api/v1/cameras") for _, path in routes)
    assert not any(path.startswith("/api/v1/ai/") for _, path in routes)
    assert not any(path.startswith("/api/v1/reports") for _, path in routes)
    assert not any(path.startswith("/uploads/") for _, path in routes)
    assert all(
        router is not websocket_api.router
        and router is not uploads.router
        for router in _included_routers(app)
    )
    assert any(router is portal.router for router in _included_routers(app))
    assert app.state.runtime_profile == "central"
    assert app.openapi()["info"]["x-aeroguard-runtime-profile"] == "central"
    assert app.dependency_overrides[get_db] is not None
    db_dependency = app.dependency_overrides[get_db]()
    db = next(db_dependency)
    try:
        assert db.get_bind() is isolated_engine
    finally:
        db_dependency.close()


def test_local_profile_mounts_local_auth_and_surveillance_routes(isolated_engine):
    app = create_local_app(
        database_engine=isolated_engine,
        start_local_runtime=False,
    )
    routes = _http_routes(app)

    assert ("POST", "/api/v1/auth/login") in routes
    assert ("GET", "/api/v1/auth/me") in routes
    assert ("POST", "/api/v1/auth/refresh") in routes
    assert ("POST", "/api/v1/auth/logout") in routes
    assert ("POST", "/api/v1/cameras/") in routes
    assert ("GET", "/api/v1/ai/events") in routes
    assert ("GET", "/api/v1/reports/summary") in routes
    assert ("GET", "/uploads/{file_path}") in routes
    assert any(
        router is websocket_api.router for router in _included_routers(app)
    )
    assert any(router is uploads.router for router in _included_routers(app))
    assert any(router is auth.local_router for router in _included_routers(app))
    assert not any(path.startswith("/api/v1/owner") for _, path in routes)
    assert not any(path.startswith("/api/v1/users") for _, path in routes)
    assert ("GET", "/api/v1/portal/account") not in routes
    assert ("POST", "/api/v1/auth/register") not in routes
    assert not any("subscription" in path for _, path in routes)
    assert ("GET", "/api/v1/license/status") in routes
    assert ("POST", "/api/v1/license/synchronize") in routes
    assert ("GET", "/api/v1/.well-known/jwks.json") not in routes
    assert not any("signing-keys" in path for _, path in routes)
    assert app.state.runtime_profile == "local"
    assert app.openapi()["info"]["x-aeroguard-runtime-profile"] == "local"
    db_dependency = app.dependency_overrides[get_db]()
    db = next(db_dependency)
    try:
        assert db.get_bind() is isolated_engine
    finally:
        db_dependency.close()


def test_local_runtime_readiness_checks_database_and_routes(
    isolated_engine, monkeypatch
):
    for name in (
        "AEROGUARD_DEV_CENTRAL_ORIGIN",
        "AEROGUARD_CENTRAL_ORIGIN",
        "AEROGUARD_TEST_ALLOW_HTTP_ORIGIN",
    ):
        monkeypatch.delenv(name, raising=False)
    app = create_local_app(
        database_engine=isolated_engine,
        start_local_runtime=False,
    )

    with TestClient(app) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "runtime_profile": "local",
        "database_name": None,
        "api_routes_ready": True,
        "central_identity_issuer": None,
    }
    assert "/health/ready" not in app.openapi()["paths"]


def test_legacy_and_local_openapi_include_their_expected_routes(
    isolated_engine, monkeypatch
):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("AEROGUARD_ALLOW_LEGACY_PROFILE", "1")
    legacy = create_legacy_compatibility_app(database_engine=isolated_engine)
    local = create_local_app(
        database_engine=isolated_engine,
        start_local_runtime=False,
    )

    legacy_schema = legacy.openapi()
    local_schema = local.openapi()

    assert legacy_schema["info"]["x-aeroguard-runtime-profile"] == "legacy"
    assert "/api/v1/portal/account" in legacy_schema["paths"]
    portal_schema = legacy_schema["components"]["schemas"]["CustomerPortalAccount"]
    assert "CustomerPortalSubscription" in json.dumps(
        portal_schema["properties"]["subscription"]
    )
    assert "CustomerPortalSubscription" in json.dumps(
        portal_schema["properties"]["subscriptions"]
    )
    assert "CustomerPortalPayment" in json.dumps(
        portal_schema["properties"]["payments"]
    )
    assert local_schema["info"]["x-aeroguard-runtime-profile"] == "local"
    assert "/api/v1/cameras/" in local_schema["paths"]
    assert "/api/v1/portal/account" not in local_schema["paths"]


def test_legacy_api_rejects_empty_login_and_requires_portal_auth(
    isolated_engine, monkeypatch
):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("AEROGUARD_ALLOW_LEGACY_PROFILE", "1")
    app = create_legacy_compatibility_app(database_engine=isolated_engine)

    client = TestClient(app)
    login_response = client.post("/api/v1/auth/login", json={})
    portal_response = client.get("/api/v1/portal/account")

    assert login_response.status_code == 422
    assert portal_response.status_code == 401


def test_legacy_profile_mounts_desktop_oauth_routes(isolated_engine, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("AEROGUARD_ALLOW_LEGACY_PROFILE", "1")
    app = create_legacy_compatibility_app(database_engine=isolated_engine)
    routes = _http_routes(app)

    assert ("POST", "/api/v1/oauth/authorize") in routes
    assert ("POST", "/api/v1/oauth/token") in routes
    assert ("POST", "/api/v1/desktop/license") in routes
    assert ("GET", "/api/v1/.well-known/jwks.json") in routes
    assert any(router is desktop_api.router for router in _included_routers(app))


def test_local_login_returns_explicit_central_authorization_diagnostic(
    isolated_engine,
):
    app = create_local_app(
        database_engine=isolated_engine,
        start_local_runtime=False,
    )

    response = TestClient(app).post("/api/v1/auth/login", json={})

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "code": "CENTRAL_IDENTITY_NOT_CONFIGURED",
        "message": (
            "Local password activation is unavailable. Connect the Desktop "
            "through the Website Central authorization flow."
        ),
    }


def test_profile_startup_does_not_connect_or_create_schema(isolated_engine):
    connections = []
    event.listen(isolated_engine, "connect", lambda *_args: connections.append(True))
    central = create_central_app(database_engine=isolated_engine)
    local = create_local_app(
        database_engine=isolated_engine,
        start_local_runtime=False,
    )

    with TestClient(central), TestClient(local):
        assert connections == []


def test_runtime_profile_and_database_configuration_fail_closed(monkeypatch):
    with pytest.raises(RuntimeError, match="must be set explicitly"):
        resolve_runtime_profile({})
    with pytest.raises(RuntimeError, match="must be central or local"):
        resolve_runtime_profile({"AEROGUARD_RUNTIME_PROFILE": "combined"})
    with pytest.raises(RuntimeError, match="AEROGUARD_CENTRAL_DATABASE_URL"):
        resolve_database_url(RuntimeProfile.CENTRAL, {})
    with pytest.raises(RuntimeError, match="targets must be different"):
        resolve_database_url(
            RuntimeProfile.LOCAL,
            {
                "AEROGUARD_LOCAL_DATABASE_URL": "sqlite://",
                "AEROGUARD_CENTRAL_DATABASE_URL": "sqlite://",
            },
        )

    monkeypatch.delenv("AEROGUARD_CENTRAL_DATABASE_URL", raising=False)
    monkeypatch.delenv("AEROGUARD_LOCAL_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="AEROGUARD_LOCAL_DATABASE_URL"):
        create_app(profile="local")


def test_profile_urls_are_explicit_and_never_fall_back_to_legacy():
    legacy_only = {"DATABASE_URL": "sqlite:///protected-legacy.db"}
    with pytest.raises(RuntimeError, match="AEROGUARD_CENTRAL_DATABASE_URL"):
        resolve_database_url(RuntimeProfile.CENTRAL, legacy_only)
    with pytest.raises(RuntimeError, match="AEROGUARD_LOCAL_DATABASE_URL"):
        resolve_database_url(RuntimeProfile.LOCAL, legacy_only)


@pytest.mark.parametrize(
    ("profile", "profile_key", "url"),
    [
        (
            RuntimeProfile.CENTRAL,
            "AEROGUARD_CENTRAL_DATABASE_URL",
            "sqlite:///central-runtime.db",
        ),
        (
            RuntimeProfile.LOCAL,
            "AEROGUARD_LOCAL_DATABASE_URL",
            "sqlite:///local-runtime.db",
        ),
    ],
)
def test_profile_url_is_selected_despite_legacy_dotenv_value(
    tmp_path, profile, profile_key, url
):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                f"AEROGUARD_RUNTIME_PROFILE={profile.value}",
                f"{profile_key}={url}",
                "DATABASE_URL=sqlite:///protected-legacy.db",
                "OTHER_SETTING=preserved",
            ]
        ),
        encoding="utf-8",
    )
    dotenv_environment = dotenv_values(env_file)

    assert dotenv_environment["OTHER_SETTING"] == "preserved"
    assert resolve_database_url(profile, dotenv_environment) == url


@pytest.mark.parametrize(
    ("profile", "key", "legacy"),
    [
        (
            RuntimeProfile.CENTRAL,
            "AEROGUARD_CENTRAL_DATABASE_URL",
            "postgresql://legacy-user:secret@db.example/aeroguard",
        ),
        (
            RuntimeProfile.LOCAL,
            "AEROGUARD_LOCAL_DATABASE_URL",
            "postgresql://legacy-user:secret@db.example/aeroguard",
        ),
    ],
)
def test_profile_rejects_protected_legacy_database_target(profile, key, legacy):
    with pytest.raises(RuntimeError, match="protected legacy database"):
        resolve_database_url(
            profile,
            {
                key: "postgresql://different-user:other-secret@db.example/aeroguard",
                "DATABASE_URL": legacy,
            },
        )


def test_empty_captured_legacy_url_does_not_skip_environment_protection():
    with pytest.raises(RuntimeError, match="protected legacy database"):
        resolve_database_url(
            RuntimeProfile.CENTRAL,
            {
                "AEROGUARD_CENTRAL_DATABASE_URL":
                    "postgresql://profile-user@db.example/aeroguard",
                "DATABASE_URL": "postgresql://legacy-user@db.example/aeroguard",
            },
            protected_legacy_url="",
        )


def test_central_and_local_reject_the_same_database_target():
    with pytest.raises(RuntimeError, match="targets must be different"):
        resolve_database_url(
            RuntimeProfile.CENTRAL,
            {
                "AEROGUARD_CENTRAL_DATABASE_URL": "postgresql://central/db",
                "AEROGUARD_LOCAL_DATABASE_URL": "postgresql://local:password@central:5432/db",
            },
        )


def test_profile_rejects_configuration_for_the_other_runtime():
    with pytest.raises(RuntimeError, match="conflicting database configuration"):
        resolve_database_url(
            RuntimeProfile.CENTRAL,
            {
                "AEROGUARD_CENTRAL_DATABASE_URL": "postgresql://central/db",
                "AEROGUARD_LOCAL_DATABASE_URL": "postgresql://local/db",
            },
        )


def test_profile_url_validation_does_not_expose_url_credentials():
    secret_url = "not-a-url-with-secret"
    with pytest.raises(RuntimeError, match="valid SQLAlchemy database URL") as error:
        resolve_database_url(
            RuntimeProfile.CENTRAL,
            {"AEROGUARD_CENTRAL_DATABASE_URL": secret_url},
        )
    assert secret_url not in str(error.value)


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("postgresql://localhost", "must include a PostgreSQL database name"),
        ("mysql://localhost/aeroguard", "supported PostgreSQL or SQLite URL"),
    ],
)
def test_profile_rejects_incomplete_or_unsupported_database_urls(url, message):
    with pytest.raises(RuntimeError, match=message):
        resolve_database_url(
            RuntimeProfile.CENTRAL,
            {"AEROGUARD_CENTRAL_DATABASE_URL": url},
        )


def test_legacy_profile_keeps_database_url_selection():
    assert (
        resolve_database_url(
            RuntimeProfile.LEGACY,
            {"DATABASE_URL": "sqlite:///legacy-runtime.db"},
        )
        == "sqlite:///legacy-runtime.db"
    )
    assert database_session._legacy_database_url_for_profile(
        "legacy", {"DATABASE_URL": "sqlite:///legacy-runtime.db"}
    ) == "sqlite:///legacy-runtime.db"
    assert (
        database_session._legacy_database_url_for_profile(
            "central", {"DATABASE_URL": "sqlite:///protected-legacy.db"}
        )
        is None
    )
    assert (
        database_session._legacy_database_url_for_profile(
            "local", {"DATABASE_URL": "sqlite:///protected-legacy.db"}
        )
        is None
    )


def test_profile_engine_uses_only_its_explicit_database_url(monkeypatch):
    monkeypatch.setenv(
        "AEROGUARD_CENTRAL_DATABASE_URL",
        "sqlite:///central-profile.db",
    )
    monkeypatch.delenv("AEROGUARD_LOCAL_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///protected-legacy.db")

    central_engine = database_session.create_profile_engine(RuntimeProfile.CENTRAL)
    try:
        assert central_engine.url.database == "central-profile.db"
    finally:
        central_engine.dispose()

    monkeypatch.delenv("AEROGUARD_CENTRAL_DATABASE_URL", raising=False)
    monkeypatch.setenv(
        "AEROGUARD_LOCAL_DATABASE_URL",
        "sqlite:///local-profile.db",
    )
    local_engine = database_session.create_profile_engine(RuntimeProfile.LOCAL)
    try:
        assert local_engine.url.database == "local-profile.db"
    finally:
        local_engine.dispose()


def test_profile_apps_bind_dependencies_to_their_own_profile_engines(monkeypatch):
    from app import main as app_main

    central_engine = create_engine("sqlite:///central-app.db")
    local_engine = create_engine("sqlite:///local-app.db")

    def profile_engine(profile):
        return {
            RuntimeProfile.CENTRAL: central_engine,
            RuntimeProfile.LOCAL: local_engine,
        }[profile]

    monkeypatch.setattr(app_main, "create_profile_engine", profile_engine)
    central_app = create_central_app()
    local_app = create_local_app(start_local_runtime=False)

    assert central_app.state.session_factory.kw["bind"] is central_engine
    assert local_app.state.session_factory.kw["bind"] is local_engine
    assert central_app.dependency_overrides[get_db] is not get_db
    assert local_app.dependency_overrides[get_db] is not get_db
    central_engine.dispose()
    local_engine.dispose()


def test_legacy_profile_requires_explicit_nonproduction_opt_in():
    with pytest.raises(RuntimeError, match="disabled in production"):
        resolve_runtime_profile(
            {
                "AEROGUARD_RUNTIME_PROFILE": "legacy",
                "AEROGUARD_ALLOW_LEGACY_PROFILE": "1",
                "ENVIRONMENT": "production",
            }
        )


def test_profile_assembly_does_not_start_local_services(isolated_engine, monkeypatch):
    from app.main import go2rtc_service

    def fail_if_started():
        raise AssertionError("go2rtc must not start during profile construction")

    monkeypatch.setattr(go2rtc_service, "start", fail_if_started)
    create_local_app(database_engine=isolated_engine, start_local_runtime=False)
    create_central_app(database_engine=isolated_engine)
