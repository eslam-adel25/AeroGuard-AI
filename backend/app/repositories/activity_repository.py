from sqlalchemy.orm import Session
from ..models.runtime_models import models_for_session


class ActivityRepository:
    def __init__(self, db: Session):
        self.db = db
        self.ActivityLog = models_for_session(db).ActivityLog

    def log(self, user_id: str, event_type: str, details: dict | None = None, ip: str | None = None, user_agent: str | None = None):
        a = self.ActivityLog(user_id=user_id, event_type=event_type, details=details or {}, ip_address=ip, user_agent=user_agent)
        self.db.add(a)
        self.db.commit()
        self.db.refresh(a)
        return a

    def get_recent_for(self, user_id: str, limit: int = 50):
        return self.db.query(self.ActivityLog).filter(self.ActivityLog.user_id == user_id).order_by(self.ActivityLog.created_at.desc()).limit(limit).all()

    def get_all(self, limit: int = 100):
        return self.db.query(self.ActivityLog).order_by(self.ActivityLog.created_at.desc()).limit(limit).all()
