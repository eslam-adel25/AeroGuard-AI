import getpass

import pytest
from sqlalchemy import Index, create_engine, text
from sqlalchemy.orm import Session

from app.cli import create_owner
from app.cli.create_owner import provision_owner
from app.core.security import verify_password
from app.database.session import Base
from app.models.models import CustomerProfile, Role, User


def test_owner_provisioning_is_verified_active_and_one_time():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            role = Role(role_name="Owner")
            db.add(role)
            db.flush()
            Index(
                "uq_users_single_owner_role_id",
                User.role_id,
                unique=True,
                sqlite_where=User.role_id == role.role_id,
            ).create(engine)

            owner = provision_owner(
                db,
                full_name="First Owner",
                username="first_owner",
                email="owner@example.com",
                password="StrongPass123!",
            )
            assert owner.is_verified is True
            assert owner.status == "Active"
            assert owner.role.role_name == "Owner"
            assert verify_password("StrongPass123!", owner.password_hash)
            assert db.query(CustomerProfile).count() == 0

            with pytest.raises(RuntimeError, match="already been provisioned"):
                provision_owner(
                    db,
                    full_name="Second Owner",
                    username="second_owner",
                    email="second@example.com",
                    password="AnotherPass123!",
                )
    finally:
        engine.dispose()


def test_owner_cli_uses_central_profile_session(tmp_path, monkeypatch, capsys):
    database_path = tmp_path / "central-owner-test.db"
    setup_engine = create_engine(f"sqlite:///{database_path}")
    Base.metadata.create_all(setup_engine)
    with Session(setup_engine) as db:
        owner_role = Role(role_name="Owner")
        db.add(owner_role)
        db.flush()
        db.execute(text("DROP INDEX IF EXISTS uq_users_single_owner_role_id"))
        db.execute(
            text(
                "CREATE UNIQUE INDEX uq_users_single_owner_role_id "
                f"ON users (role_id) WHERE role_id = '{owner_role.role_id}'"
            )
        )
        db.commit()
    setup_engine.dispose()

    monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", "central")
    monkeypatch.setenv(
        "AEROGUARD_CENTRAL_DATABASE_URL",
        f"sqlite:///{database_path}",
    )
    monkeypatch.setenv("AEROGUARD_LOCAL_DATABASE_URL", "")
    monkeypatch.setenv("DATABASE_URL", "")
    answers = iter(("CLI Owner", "cli_owner", "cli-owner@example.com"))
    monkeypatch.setattr("builtins.input", lambda _prompt: next(answers))
    passwords = iter(("StrongPass123!", "StrongPass123!"))
    monkeypatch.setattr(getpass, "getpass", lambda _prompt: next(passwords))

    assert create_owner.main() == 0
    assert "Owner account 'cli_owner' created successfully." in capsys.readouterr().out

    verify_engine = create_engine(f"sqlite:///{database_path}")
    try:
        with Session(verify_engine) as db:
            owner = db.query(User).filter(User.username == "cli_owner").one()
            assert owner.role.role_name == "Owner"
            assert owner.status == "Active"
            assert owner.is_verified is True
    finally:
        verify_engine.dispose()


def test_owner_cli_rejects_local_profile_before_prompting(monkeypatch, capsys):
    monkeypatch.setenv("AEROGUARD_RUNTIME_PROFILE", "local")
    monkeypatch.setenv("AEROGUARD_LOCAL_DATABASE_URL", "sqlite://")
    monkeypatch.delenv("AEROGUARD_CENTRAL_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    def unexpected_prompt(_prompt):
        raise AssertionError("Local profile must be rejected before prompting.")

    monkeypatch.setattr("builtins.input", unexpected_prompt)

    assert create_owner.main() == 1
    assert "requires the Central runtime profile" in capsys.readouterr().err
