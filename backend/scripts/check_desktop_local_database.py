"""Read-only preflight for the Desktop Local PostgreSQL runtime."""

from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError


LOCAL_DATABASE = "aeroguard_local"
LOCAL_VERSION_TABLE = "alembic_version_local"


def _safe_error(error: Exception) -> str:
    original = getattr(error, "orig", error)
    message = str(original)
    message = re.sub(
        r"(?i)(postgres(?:ql)?(?:\+\w+)?://)[^\s'\"@]+@",
        r"\1***@",
        message,
    )
    message = re.sub(
        r"(?i)(password\s*=\s*)('[^']*'|\"[^\"]*\"|[^\s,;]+)",
        r"\1***",
        message,
    )
    return message or type(error).__name__


def _read_database_url(env_path: Path) -> URL:
    try:
        values = dotenv_values(env_path)
        raw_url = values.get("DATABASE_URL")
        if not isinstance(raw_url, str) or not raw_url.strip():
            raise ValueError("DATABASE_URL is not set in backend/.env.")
        source_url = make_url(raw_url.strip())
    except (OSError, ValueError, TypeError) as error:
        raise RuntimeError(str(error)) from None
    except Exception as error:
        raise RuntimeError(
            "DATABASE_URL in backend/.env is not a valid SQLAlchemy URL."
        ) from error

    if source_url.get_backend_name().lower() not in {"postgres", "postgresql"}:
        raise RuntimeError(
            "DATABASE_URL must use PostgreSQL for the Local Desktop database preflight."
        )
    if not source_url.database:
        raise RuntimeError("DATABASE_URL must include a PostgreSQL database name.")
    if source_url.database.casefold() == LOCAL_DATABASE:
        raise RuntimeError(
            "DATABASE_URL must identify a database separate from aeroguard_local."
        )

    host = (source_url.host or "localhost").strip("[]").lower()
    if host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("The configured PostgreSQL server is not a local loopback host.")

    return source_url


def _read_only_connection(url: URL):
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    connection = None
    transaction = None
    try:
        connection = engine.connect()
        transaction = connection.begin()
        connection.execute(text("SET TRANSACTION READ ONLY"))
        return engine, connection, transaction
    except Exception:
        if transaction is not None and transaction.is_active:
            transaction.rollback()
        if connection is not None:
            connection.close()
        engine.dispose()
        raise


def _expected_local_schema(repo_root: Path):
    backend_path = repo_root / "backend"
    sys.path.insert(0, str(backend_path))
    try:
        from app.models.local import LocalBase
    finally:
        sys.path.remove(str(backend_path))

    expected_tables = {
        table.name: {column.name for column in table.columns}
        for table in LocalBase.metadata.sorted_tables
    }

    revisions: set[str] = set()
    parent_revisions: set[str] = set()
    versions_path = repo_root / "alembic_local" / "versions"
    for migration_path in versions_path.glob("*.py"):
        if migration_path.name == "__init__.py":
            continue
        module = ast.parse(migration_path.read_text(encoding="utf-8"))
        assignments = {}
        for node in module.body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id in {
                    "revision",
                    "down_revision",
                }:
                    assignments[target.id] = ast.literal_eval(node.value)

        revision = assignments.get("revision")
        if not isinstance(revision, str):
            raise RuntimeError(
                f"Local migration has no valid revision identifier: {migration_path.name}"
            )
        revisions.add(revision)
        down_revision = assignments.get("down_revision")
        if isinstance(down_revision, str):
            parent_revisions.add(down_revision)
        elif isinstance(down_revision, (list, tuple)):
            parent_revisions.update(
                value for value in down_revision if isinstance(value, str)
            )
        elif down_revision is not None:
            raise RuntimeError(
                f"Local migration has an invalid parent revision: {migration_path.name}"
            )

    expected_revisions = revisions - parent_revisions
    if not expected_revisions:
        raise RuntimeError("No Local Alembic migration head is configured.")
    return expected_tables, expected_revisions


def verify_local_database(env_path: Path, repo_root: Path) -> dict[str, object]:
    source_url = _read_database_url(env_path)
    local_url = source_url.set(database=LOCAL_DATABASE)
    catalog_url = source_url.set(database="postgres")

    catalog_engine = catalog_connection = catalog_transaction = None
    local_engine = local_connection = local_transaction = None
    try:
        try:
            catalog_engine, catalog_connection, catalog_transaction = _read_only_connection(
                catalog_url
            )
        except Exception as error:
            raise RuntimeError(
                "Could not connect to the local PostgreSQL catalog for the read-only preflight: "
                f"{_safe_error(error)}"
            ) from None

        exists = catalog_connection.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = :name)"),
            {"name": LOCAL_DATABASE},
        ).scalar_one()
        catalog_transaction.rollback()
        catalog_transaction = None
        catalog_connection.close()
        catalog_connection = None
        catalog_engine.dispose()
        catalog_engine = None

        if not exists:
            raise RuntimeError(
                "PostgreSQL is reachable, but aeroguard_local does not exist. "
                "The launcher will not create it or use another database."
            )

        expected_tables, expected_revisions = _expected_local_schema(repo_root)
        try:
            local_engine, local_connection, local_transaction = _read_only_connection(
                local_url
            )
        except Exception as error:
            raise RuntimeError(
                "aeroguard_local exists, but a read-only connection could not be opened: "
                f"{_safe_error(error)}"
            ) from None

        actual_columns: dict[str, set[str]] = {}
        for table_name, column_name in local_connection.execute(
            text(
                "SELECT table_name, column_name "
                "FROM information_schema.columns "
                "WHERE table_schema = 'public'"
            )
        ):
            actual_columns.setdefault(table_name, set()).add(column_name)

        missing_tables = sorted(set(expected_tables) - set(actual_columns))
        missing_columns = sorted(
            f"{table}.{column}"
            for table, columns in expected_tables.items()
            if table in actual_columns
            for column in columns - actual_columns[table]
        )

        version_table_exists = LOCAL_VERSION_TABLE in actual_columns
        actual_revisions: set[str] = set()
        if version_table_exists:
            actual_revisions = set(
                local_connection.execute(
                    text(f'SELECT version_num FROM public."{LOCAL_VERSION_TABLE}"')
                ).scalars()
            )

        if missing_tables or missing_columns or actual_revisions != expected_revisions:
            details = []
            if missing_tables:
                details.append("missing tables: " + ", ".join(missing_tables))
            if missing_columns:
                details.append("missing columns: " + ", ".join(missing_columns))
            if actual_revisions != expected_revisions:
                if not version_table_exists:
                    details.append(f"missing {LOCAL_VERSION_TABLE} migration version table")
                else:
                    details.append(
                        f"Local migration revision is not current (expected "
                        f"{', '.join(sorted(expected_revisions))}; found "
                        f"{', '.join(sorted(actual_revisions)) or 'none'})"
                    )
            raise RuntimeError(
                "aeroguard_local is incomplete or does not match the Local ORM/migration "
                "requirements: "
                + "; ".join(details)
                + ". No migration or database change was attempted."
            )

        return {
            "database": LOCAL_DATABASE,
            "connection_url": local_url.render_as_string(hide_password=False),
            "table_count": len(expected_tables),
        }
    except SQLAlchemyError as error:
        raise RuntimeError(
            f"Read-only database inspection failed: {_safe_error(error)}"
        ) from None
    finally:
        for transaction in (local_transaction, catalog_transaction):
            if transaction is not None and transaction.is_active:
                transaction.rollback()
        for connection in (local_connection, catalog_connection):
            if connection is not None:
                connection.close()
        for engine in (local_engine, catalog_engine):
            if engine is not None:
                engine.dispose()


def main() -> int:
    if len(sys.argv) not in {3, 4} or (
        len(sys.argv) == 4 and sys.argv[3] != "--launcher"
    ):
        print(
            "Usage: check_desktop_local_database.py <backend.env> "
            "<repository_root> [--launcher]",
            file=sys.stderr,
        )
        return 2
    try:
        result = verify_local_database(Path(sys.argv[1]), Path(sys.argv[2]))
    except Exception as error:
        print(f"Local database preflight failed: {error}", file=sys.stderr)
        return 1
    if len(sys.argv) == 4:
        print(json.dumps(result))
    else:
        print(
            "Local database preflight passed: "
            f"{result['database']} with {result['table_count']} ORM tables."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
