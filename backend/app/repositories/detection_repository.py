from sqlalchemy.orm import Session
from ..models.runtime_models import models_for_session

class DetectionRepository:
    def __init__(self, db: Session):
        self.db = db
        self.Detection = models_for_session(db).Detection

    def save_detection(self, detection):
        self.db.add(detection)
        self.db.commit()
        self.db.refresh(detection)
        return detection

    def get_detections(
        self,
        camera_id: str | None = None,
        owner_id: str | None = None,
        is_admin: bool = False,
        limit: int = 100,
        offset: int = 0,
    ):
        Detection = self.Detection
        q = self.db.query(Detection)
        if camera_id:
            q = q.filter(Detection.camera_id == camera_id)
        if owner_id and not is_admin:
            q = q.filter(Detection.owner_id == owner_id)
        return q.order_by(Detection.detected_at.desc()).offset(offset).limit(limit).all()