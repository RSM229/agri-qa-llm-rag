import uuid
from sqlalchemy.orm import Session
from sqlalchemy import desc
from app.models.db_models import User, ChatSession, Message, UserSettings


class StorageService:
    def __init__(self, db: Session):
        self.db = db

    def create_user(self, username: str, password_hash: str) -> User:
        user = User(
            id=str(uuid.uuid4()),
            username=username,
            password_hash=password_hash
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def get_user_by_username(self, username: str) -> User | None:
        return self.db.query(User).filter(User.username == username).first()

    def get_user_by_id(self, user_id: str) -> User | None:
        return self.db.query(User).filter(User.id == user_id).first()

    def delete_user(self, username: str) -> bool:
        user = self.get_user_by_username(username)
        if user:
            self.db.delete(user)
            self.db.commit()
            return True
        return False

    def create_session(self, user_id: str, title: str = "新会话") -> ChatSession:
        session = ChatSession(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title
        )
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return session

    def get_sessions(self, user_id: str) -> list[ChatSession]:
        return self.db.query(ChatSession).filter(ChatSession.user_id == user_id).order_by(desc(ChatSession.updated_at)).all()

    def get_session(self, session_id: str) -> ChatSession | None:
        return self.db.query(ChatSession).filter(ChatSession.id == session_id).first()

    def update_session_title(self, session_id: str, title: str) -> ChatSession | None:
        session = self.get_session(session_id)
        if session:
            session.title = title
            self.db.commit()
            self.db.refresh(session)
        return session

    def delete_session(self, session_id: str) -> bool:
        session = self.get_session(session_id)
        if session:
            self.db.delete(session)
            self.db.commit()
            return True
        return False

    def add_message(self, session_id: str, role: str, content: str, reasoning_content: str = None) -> Message:
        message = Message(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role=role,
            content=content,
            reasoning_content=reasoning_content
        )
        self.db.add(message)
        self.db.commit()
        self.db.refresh(message)

        session = self.get_session(session_id)
        if session:
            session.title = content[:50] if len(content) > 50 else content
            self.db.commit()

        return message

    def get_messages(self, session_id: str, limit: int = 0) -> list[Message]:
        query = self.db.query(Message).filter(Message.session_id == session_id).order_by(Message.created_at)
        if limit > 0:
            query = query.limit(limit)
        return query.all()

    def delete_messages(self, session_id: str) -> bool:
        try:
            self.db.query(Message).filter(Message.session_id == session_id).delete()
            self.db.commit()
            return True
        except Exception:
            return False

    def get_user_settings(self, user_id: str) -> dict:
        settings = self.db.query(UserSettings).filter(UserSettings.user_id == user_id).first()
        if settings:
            return settings.settings
        return {}

    def update_user_settings(self, user_id: str, settings: dict) -> UserSettings:
        existing = self.db.query(UserSettings).filter(UserSettings.user_id == user_id).first()
        if existing:
            existing.settings = settings
        else:
            existing = UserSettings(
                id=str(uuid.uuid4()),
                user_id=user_id,
                settings=settings
            )
            self.db.add(existing)
        self.db.commit()
        self.db.refresh(existing)
        return existing
