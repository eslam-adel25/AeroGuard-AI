from sqlalchemy.orm import Session, joinedload
from ..models.runtime_models import models_for_session

class UserRepository:
    def __init__(self, db: Session):
        self.db = db
        models = models_for_session(db)
        self.User = models.User
        self.CustomerProfile = models.CustomerProfile

    def _user_query(self):
        query = self.db.query(self.User)
        if hasattr(self.User, "role"):
            query = query.options(joinedload(self.User.role))
        return query

    def get_user_by_username(self, username: str):
        """البحث عن مستخدم معين مع جلب رتبته لضمان نجاح التوكن"""
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local identity does not support username authentication.")
        return self._user_query().filter(self.User.username == username).first()

    def get_user_by_email(self, email: str):
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local identity does not store Central email addresses.")
        return self._user_query().filter(self.User.email == email).first()

    def get_user_by_id(self, user_id: str):
        return self._user_query().filter(self.User.user_id == user_id).first()

    def get_all_users(self):
        """جلب كافة المستخدمين المسجلين لعرضهم في جدول الموظفين (صفحة 148)"""
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local identity projections cannot be listed as Central users.")
        # استخدام joinedload يحل مشكلة الـ 422 لأنه يملأ حقل 'role' الذي ينتظره الفرونتيند
        return self._user_query().all()

    def create_user(self, user_model):
        """إضافة موظف أمن جديد للقاعدة"""
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local identities are projected from Central.")
        self.db.add(user_model)
        self.db.commit()
        self.db.refresh(user_model)
        return user_model

    def update_user_status(self, user_id: str, new_status: str):
        """تحديث حالة المستخدم (Active/Inactive) - Soft Delete (صفحة 205)"""
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local identity status is projected from Central.")
        user = self.db.query(self.User).filter(self.User.user_id == user_id).first()
        if user:
            user.status = new_status
            self.db.commit()
            return True
        return False

    def mark_verified(self, user_id: str):
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local verification state is projected from Central.")
        user = self.db.query(self.User).filter(self.User.user_id == user_id).first()
        if user:
            user.is_verified = True
            profile = (
                self.db.query(self.CustomerProfile)
                .filter(self.CustomerProfile.user_id == user.user_id)
                .with_for_update()
                .first()
            )
            if (
                profile
                and profile.workflow_status == "AWAITING_EMAIL_VERIFICATION"
            ):
                profile.workflow_status = "UNREAD"
                profile.account_status = "PENDING"
            self.db.commit()
            return True
        return False

    def set_last_login(self, user_id: str):
        if self.db.info.get("aeroguard_runtime_profile") == "local":
            raise RuntimeError("Local login is unavailable until Central activation is configured.")
        user = self.db.query(self.User).filter(self.User.user_id == user_id).first()
        if user:
            from sqlalchemy import func
            user.last_login = func.now()
            self.db.commit()
            return True
        return False