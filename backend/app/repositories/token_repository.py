from sqlalchemy.orm import Session
from ..models.runtime_models import models_for_session
from datetime import datetime

class TokenRepository:
    def __init__(self, db: Session):
        self.db = db
        models = models_for_session(db)
        self.RefreshToken = models.RefreshToken
        self.EmailVerificationToken = models.EmailVerificationToken

    def create_refresh_token(self, token_obj):
        if self.RefreshToken is None:
            raise RuntimeError("Central refresh tokens are unavailable in Local.")
        self.db.add(token_obj)
        self.db.commit()
        self.db.refresh(token_obj)
        return token_obj

    def get_refresh_token(self, token: str):
        if self.RefreshToken is None:
            raise RuntimeError("Central refresh tokens are unavailable in Local.")
        return self.db.query(self.RefreshToken).filter(self.RefreshToken.token == token).first()

    def revoke_refresh_token(self, token: str):
        if self.RefreshToken is None:
            raise RuntimeError("Central refresh tokens are unavailable in Local.")
        rt = self.get_refresh_token(token)
        if rt:
            rt.revoked = True
            self.db.commit()
            return True
        return False

    def create_email_verification(self, ev):
        if self.EmailVerificationToken is None:
            raise RuntimeError("Email verification tokens are unavailable in Local.")
        self.db.add(ev)
        self.db.commit()
        self.db.refresh(ev)
        return ev

    def get_email_verification(self, token: str):
        if self.EmailVerificationToken is None:
            raise RuntimeError("Email verification tokens are unavailable in Local.")
        return self.db.query(self.EmailVerificationToken).filter(self.EmailVerificationToken.token == token).first()

    def delete_email_verification(self, token_id):
        if self.EmailVerificationToken is None:
            raise RuntimeError("Email verification tokens are unavailable in Local.")
        ev = self.db.query(self.EmailVerificationToken).filter(self.EmailVerificationToken.token_id == token_id).first()
        if ev:
            self.db.delete(ev)
            self.db.commit()
            return True
        return False


class LocalSessionRepository:
    def __init__(self, db: Session):
        if db.info.get("aeroguard_runtime_profile") != "local":
            raise RuntimeError("Local sessions require a Local runtime session.")
        self.db = db
        self.LocalSession = models_for_session(db).LocalSession

    def create(self, session_record):
        if not isinstance(session_record, self.LocalSession):
            raise TypeError("A LocalSession mapping is required.")
        self.db.add(session_record)
        self.db.commit()
        self.db.refresh(session_record)
        return session_record

    def get(self, session_id):
        return (
            self.db.query(self.LocalSession)
            .filter(self.LocalSession.id == session_id)
            .first()
        )

    def revoke(self, session_id) -> bool:
        session_record = self.get(session_id)
        if session_record is None:
            return False
        session_record.revoked = True
        self.db.commit()
        return True
