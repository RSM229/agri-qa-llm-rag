import uuid
import json
from typing import List, Optional, Dict, Any
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import desc, or_, and_
from app.models.db_models import (
    User, ChatSession, Message, Knowledge, KnowledgeChunk, KnowledgeVersion,
    Diagnosis, Feedback, UserSettings, FileMeta, SystemLog,
    Favorite, KnowledgeSource, CaseRecord
)


class StorageService:
    def __init__(self, db: Session):
        self.db = db

    # User management
    def create_user(
        self,
        username: str,
        password_hash: str,
        role: str = "user",
        email: Optional[str] = None,
        phone: Optional[str] = None,
    ) -> User:
        user = User(
            id=str(uuid.uuid4()),
            username=username,
            password_hash=password_hash,
            role=role,
            email=email,
            phone=phone,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def get_user_by_email(self, email: str) -> Optional[User]:
        return self.db.query(User).filter(User.email == email).first()

    def get_user_by_phone(self, phone: str) -> Optional[User]:
        return self.db.query(User).filter(User.phone == phone).first()

    def get_user_by_wechat_openid(self, openid: str) -> Optional[User]:
        return self.db.query(User).filter(User.wechat_openid == openid).first()

    def get_user_by_username(self, username: str) -> Optional[User]:
        return self.db.query(User).filter(User.username == username).first()

    def get_user_by_id(self, user_id: str) -> Optional[User]:
        return self.db.query(User).filter(User.id == user_id).first()

    def get_users(self, skip: int = 0, limit: int = 100,
                  keyword: Optional[str] = None, role: Optional[str] = None) -> List[User]:
        query = self.db.query(User)
        if keyword and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            query = query.filter(or_(User.username.ilike(pattern), User.email.ilike(pattern)))
        if role:
            query = query.filter(User.role == role)
        return query.offset(skip).limit(limit).all()

    def update_user(self, user_id: str, **kwargs) -> Optional[User]:
        user = self.get_user_by_id(user_id)
        if user:
            for key, value in kwargs.items():
                if hasattr(user, key):
                    setattr(user, key, value)
            self.db.commit()
            self.db.refresh(user)
        return user

    def delete_user(self, username: str) -> bool:
        user = self.get_user_by_username(username)
        if user:
            self.db.delete(user)
            self.db.commit()
            return True
        return False

    # Session management
    def create_session(self, user_id: str, title: str = "新会话", session_type: str = "chat") -> ChatSession:
        session = ChatSession(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            session_type=session_type
        )
        self.db.add(session)
        self.db.commit()
        self.db.refresh(session)
        return session

    def get_sessions(
        self,
        user_id: str,
        session_type: Optional[str] = None,
        skip: int = 0,
        limit: Optional[int] = None,
    ) -> List[ChatSession]:
        query = self.db.query(ChatSession).filter(ChatSession.user_id == user_id)
        if session_type:
            query = query.filter(ChatSession.session_type == session_type)
        query = query.order_by(desc(ChatSession.updated_at))
        if skip:
            query = query.offset(skip)
        if limit:
            query = query.limit(limit)
        return query.all()

    def get_session(self, session_id: str) -> Optional[ChatSession]:
        return self.db.query(ChatSession).filter(ChatSession.id == session_id).first()

    def update_session_title(self, session_id: str, title: str) -> Optional[ChatSession]:
        session = self.get_session(session_id)
        if session:
            session.title = title
            self.db.commit()
            self.db.refresh(session)
        return session

    def update_session_status(self, session_id: str, status: str) -> Optional[ChatSession]:
        session = self.get_session(session_id)
        if session:
            session.status = status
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

    # Message management
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        reasoning_content: Optional[str] = None,
        message_type: str = "text",
        images: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Message:
        message = Message(
            id=str(uuid.uuid4()),
            session_id=session_id,
            role=role,
            content=content,
            reasoning_content=reasoning_content,
            message_type=message_type,
            images=images or [],
            meta=metadata or {}
        )
        self.db.add(message)
        self.db.commit()
        self.db.refresh(message)

        # Update session title if first message
        session = self.get_session(session_id)
        if session and len(self.get_messages(session_id)) == 1:
            session.title = content[:50] + ("..." if len(content) > 50 else "")
            self.db.commit()

        return message

    def get_messages(self, session_id: str, limit: int = 0) -> List[Message]:
        query = self.db.query(Message).filter(Message.session_id == session_id)
        if limit > 0:
            return list(reversed(query.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit).all()))
        return query.order_by(Message.created_at, Message.id).all()

    def get_message(self, message_id: str) -> Optional[Message]:
        return self.db.query(Message).filter(Message.id == message_id).first()

    def update_message(self, message_id: str, **kwargs) -> Optional[Message]:
        message = self.get_message(message_id)
        if message:
            for key, value in kwargs.items():
                if hasattr(message, key):
                    setattr(message, key, value)
            self.db.commit()
            self.db.refresh(message)
        return message

    def delete_messages(self, session_id: str) -> bool:
        try:
            self.db.query(Message).filter(Message.session_id == session_id).delete()
            self.db.commit()
            return True
        except Exception:
            return False

    # Knowledge management
    def create_knowledge(self, **kwargs) -> Knowledge:
        knowledge = Knowledge(id=str(uuid.uuid4()), **kwargs)
        self.db.add(knowledge)
        self.db.commit()
        self.db.refresh(knowledge)
        return knowledge

    def get_knowledge(self, knowledge_id: str) -> Optional[Knowledge]:
        return self.db.query(Knowledge).filter(Knowledge.id == knowledge_id).first()

    def get_knowledge_list(
        self,
        category: Optional[str] = None,
        crop: Optional[str] = None,
        pest_disease: Optional[str] = None,
        status: Optional[str] = None,
        keyword: Optional[str] = None,
        skip: int = 0,
        limit: int = 20
    ) -> List[Knowledge]:
        query = self.db.query(Knowledge)
        if category:
            query = query.filter(Knowledge.category == category)
        if crop:
            query = query.filter(Knowledge.crop == crop)
        if pest_disease:
            query = query.filter(Knowledge.pest_disease == pest_disease)
        if status:
            query = query.filter(Knowledge.status == status)
        if keyword and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            query = query.filter(or_(
                Knowledge.title.ilike(pattern),
                Knowledge.content.ilike(pattern),
                Knowledge.crop.ilike(pattern),
                Knowledge.pest_disease.ilike(pattern),
            ))
        return query.order_by(desc(Knowledge.updated_at)).offset(skip).limit(limit).all()

    def update_knowledge(self, knowledge_id: str, **kwargs) -> Optional[Knowledge]:
        knowledge = self.get_knowledge(knowledge_id)
        if knowledge:
            changed_by = kwargs.pop("changed_by", None)
            self.db.add(KnowledgeVersion(
                id=str(uuid.uuid4()), knowledge_id=knowledge.id,
                version=knowledge.version or 1, title=knowledge.title,
                content=knowledge.content, category=knowledge.category,
                crop=knowledge.crop, pest_disease=knowledge.pest_disease,
                source=knowledge.source, source_url=knowledge.source_url,
                author=knowledge.author, status=knowledge.status, changed_by=changed_by,
            ))
            for key, value in kwargs.items():
                if hasattr(knowledge, key):
                    setattr(knowledge, key, value)
            knowledge.version = (knowledge.version or 1) + 1
            knowledge.updated_at = datetime.utcnow()
            self.db.commit()
            self.db.refresh(knowledge)
        return knowledge

    def get_knowledge_versions(self, knowledge_id: str) -> List[KnowledgeVersion]:
        return self.db.query(KnowledgeVersion).filter(
            KnowledgeVersion.knowledge_id == knowledge_id
        ).order_by(desc(KnowledgeVersion.version)).all()

    def get_knowledge_version(self, version_id: str) -> Optional[KnowledgeVersion]:
        return self.db.query(KnowledgeVersion).filter(KnowledgeVersion.id == version_id).first()

    def delete_knowledge(self, knowledge_id: str) -> bool:
        knowledge = self.get_knowledge(knowledge_id)
        if knowledge:
            self.db.delete(knowledge)
            self.db.commit()
            return True
        return False

    def add_knowledge_chunk(self, knowledge_id: str, chunk_index: int, content: str, metadata: Dict = None) -> KnowledgeChunk:
        chunk = KnowledgeChunk(
            id=str(uuid.uuid4()),
            knowledge_id=knowledge_id,
            chunk_index=chunk_index,
            content=content,
            meta=metadata or {}
        )
        self.db.add(chunk)
        self.db.commit()
        self.db.refresh(chunk)
        return chunk

    def get_knowledge_chunks(self, knowledge_id: str) -> List[KnowledgeChunk]:
        return self.db.query(KnowledgeChunk).filter(
            KnowledgeChunk.knowledge_id == knowledge_id
        ).order_by(KnowledgeChunk.chunk_index).all()

    def delete_knowledge_chunks(self, knowledge_id: str) -> bool:
        try:
            self.db.query(KnowledgeChunk).filter(KnowledgeChunk.knowledge_id == knowledge_id).delete()
            self.db.commit()
            return True
        except Exception:
            return False

    # Diagnosis management
    def create_diagnosis(self, **kwargs) -> Diagnosis:
        diagnosis = Diagnosis(id=str(uuid.uuid4()), **kwargs)
        self.db.add(diagnosis)
        self.db.commit()
        self.db.refresh(diagnosis)
        return diagnosis

    def get_diagnosis(self, diagnosis_id: str) -> Optional[Diagnosis]:
        return self.db.query(Diagnosis).filter(Diagnosis.id == diagnosis_id).first()

    def get_diagnosis_by_session(self, session_id: str) -> Optional[Diagnosis]:
        return self.db.query(Diagnosis).filter(Diagnosis.session_id == session_id).first()

    def get_diagnoses(self, status: Optional[str] = None, expert_reviewed: Optional[bool] = None,
                      user_id: Optional[str] = None, skip: int = 0, limit: int = 50) -> List[Diagnosis]:
        query = self.db.query(Diagnosis)
        if status:
            query = query.filter(Diagnosis.status == status)
        if expert_reviewed is not None:
            query = query.filter(Diagnosis.expert_reviewed == expert_reviewed)
        if user_id:
            query = query.filter(Diagnosis.user_id == user_id)
        return query.order_by(desc(Diagnosis.created_at)).offset(skip).limit(limit).all()

    def update_diagnosis(self, diagnosis_id: str, **kwargs) -> Optional[Diagnosis]:
        diagnosis = self.get_diagnosis(diagnosis_id)
        if diagnosis:
            for key, value in kwargs.items():
                if hasattr(diagnosis, key):
                    setattr(diagnosis, key, value)
            self.db.commit()
            self.db.refresh(diagnosis)
        return diagnosis

    # Feedback management
    def create_feedback(self, **kwargs) -> Feedback:
        feedback = Feedback(id=str(uuid.uuid4()), **kwargs)
        self.db.add(feedback)
        self.db.commit()
        self.db.refresh(feedback)
        return feedback

    def get_feedback(self, feedback_id: str) -> Optional[Feedback]:
        return self.db.query(Feedback).filter(Feedback.id == feedback_id).first()

    def update_feedback(self, feedback_id: str, **kwargs) -> Optional[Feedback]:
        feedback = self.get_feedback(feedback_id)
        if feedback:
            for key, value in kwargs.items():
                if hasattr(feedback, key):
                    setattr(feedback, key, value)
            self.db.commit()
            self.db.refresh(feedback)
        return feedback

    def get_feedback_list(self, session_id: Optional[str] = None) -> List[Feedback]:
        query = self.db.query(Feedback)
        if session_id:
            query = query.filter(Feedback.session_id == session_id)
        return query.order_by(desc(Feedback.created_at)).all()

    # User settings
    def get_user_settings(self, user_id: str) -> Dict:
        settings = self.db.query(UserSettings).filter(UserSettings.user_id == user_id).first()
        if settings:
            return settings.settings
        return {}

    def update_user_settings(self, user_id: str, settings: Dict) -> UserSettings:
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

    # File management
    def create_file_meta(self, **kwargs) -> FileMeta:
        file_meta = FileMeta(id=str(uuid.uuid4()), **kwargs)
        self.db.add(file_meta)
        self.db.commit()
        self.db.refresh(file_meta)
        return file_meta

    def get_file_meta(self, file_id: str) -> Optional[FileMeta]:
        return self.db.query(FileMeta).filter(FileMeta.id == file_id).first()

    def delete_file_meta(self, file_id: str) -> bool:
        file_meta = self.get_file_meta(file_id)
        if not file_meta:
            return False
        self.db.delete(file_meta)
        self.db.commit()
        return True

    # Favorites
    def create_favorite(self, **kwargs) -> Favorite:
        favorite = Favorite(id=str(uuid.uuid4()), **kwargs)
        self.db.add(favorite)
        self.db.commit()
        self.db.refresh(favorite)
        return favorite

    def get_favorites(self, user_id: str, item_type: Optional[str] = None) -> List[Favorite]:
        query = self.db.query(Favorite).filter(Favorite.user_id == user_id)
        if item_type:
            query = query.filter(Favorite.item_type == item_type)
        return query.order_by(desc(Favorite.created_at)).all()

    def get_favorite_by_item(self, user_id: str, item_type: str, item_id: str) -> Optional[Favorite]:
        return self.db.query(Favorite).filter(
            Favorite.user_id == user_id,
            Favorite.item_type == item_type,
            Favorite.item_id == item_id,
        ).first()

    def delete_favorite(self, favorite_id: str, user_id: str) -> bool:
        favorite = self.db.query(Favorite).filter(
            Favorite.id == favorite_id, Favorite.user_id == user_id
        ).first()
        if favorite:
            self.db.delete(favorite)
            self.db.commit()
            return True
        return False

    # Knowledge sources
    def create_knowledge_source(self, **kwargs) -> KnowledgeSource:
        source = KnowledgeSource(id=str(uuid.uuid4()), **kwargs)
        self.db.add(source)
        self.db.commit()
        self.db.refresh(source)
        return source

    def get_knowledge_sources(self) -> List[KnowledgeSource]:
        return self.db.query(KnowledgeSource).order_by(desc(KnowledgeSource.created_at)).all()

    def get_knowledge_source(self, source_id: str) -> Optional[KnowledgeSource]:
        return self.db.query(KnowledgeSource).filter(KnowledgeSource.id == source_id).first()

    def update_knowledge_source(self, source_id: str, **kwargs) -> Optional[KnowledgeSource]:
        source = self.get_knowledge_source(source_id)
        if source:
            for key, value in kwargs.items():
                if hasattr(source, key):
                    setattr(source, key, value)
            self.db.commit()
            self.db.refresh(source)
        return source

    def delete_knowledge_source(self, source_id: str) -> bool:
        source = self.get_knowledge_source(source_id)
        if source:
            self.db.delete(source)
            self.db.commit()
            return True
        return False

    # Case records (案例库)
    def create_case(self, **kwargs) -> CaseRecord:
        case = CaseRecord(id=str(uuid.uuid4()), **kwargs)
        self.db.add(case)
        self.db.commit()
        self.db.refresh(case)
        return case

    def get_case(self, case_id: str) -> Optional[CaseRecord]:
        return self.db.query(CaseRecord).filter(CaseRecord.id == case_id).first()

    def get_cases(self, status: Optional[str] = None, crop: Optional[str] = None,
                  skip: int = 0, limit: int = 20) -> List[CaseRecord]:
        query = self.db.query(CaseRecord)
        if status:
            query = query.filter(CaseRecord.status == status)
        if crop:
            query = query.filter(CaseRecord.crop == crop)
        return query.order_by(desc(CaseRecord.updated_at)).offset(skip).limit(limit).all()

    def update_case(self, case_id: str, **kwargs) -> Optional[CaseRecord]:
        case = self.get_case(case_id)
        if case:
            for key, value in kwargs.items():
                if hasattr(case, key):
                    setattr(case, key, value)
            self.db.commit()
            self.db.refresh(case)
        return case

    def delete_case(self, case_id: str) -> bool:
        case = self.get_case(case_id)
        if case:
            self.db.delete(case)
            self.db.commit()
            return True
        return False

    # System logs
    def add_log(self, level: str, module: str, message: str, details: Dict = None, user_id: str = None) -> SystemLog:
        log = SystemLog(
            id=str(uuid.uuid4()),
            level=level,
            module=module,
            message=message,
            details=details or {},
            user_id=user_id
        )
        self.db.add(log)
        self.db.commit()
        return log

    def get_logs(self, level: Optional[str] = None, module: Optional[str] = None,
                 skip: int = 0, limit: int = 100) -> List[SystemLog]:
        query = self.db.query(SystemLog)
        if level:
            query = query.filter(SystemLog.level == level)
        if module:
            query = query.filter(SystemLog.module == module)
        return query.order_by(desc(SystemLog.created_at)).offset(skip).limit(limit).all()
