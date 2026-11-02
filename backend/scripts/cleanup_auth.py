"""Delete expired shared auth records: python -m scripts.cleanup_auth."""
from datetime import datetime
from app.database import SessionLocal
from app.models.db_models import AuthBudget, SmsChallenge, RevokedToken, RegistrationInvitation

if __name__ == '__main__':
    with SessionLocal() as db:
        for model in (AuthBudget, SmsChallenge, RevokedToken, RegistrationInvitation):
            db.query(model).filter(model.expires_at < datetime.utcnow()).delete(synchronize_session=False)
        db.commit()
