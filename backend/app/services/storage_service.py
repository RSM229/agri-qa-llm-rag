import uuid
import json
from functools import wraps
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from sqlalchemy import desc, or_, and_, func
from app.models.db_models import (
    User, ChatSession, Message, Knowledge, KnowledgeChunk, KnowledgeVersion,
    Diagnosis, Feedback, UserSettings, FileMeta, SystemLog,
    Favorite, KnowledgeSource, CaseRecord, FileCleanup
)


def _serialize_knowledge_write(operation):
    @wraps(operation)
    def serialized(*args, **kwargs):
        from app.services.rag.indexer import DEFAULT_PERSIST_DIR
        from app.services.rag.vector_store import writer_lock
        # Publication checks and pointer switching must not interleave with maintenance.
        with writer_lock(DEFAULT_PERSIST_DIR):
            return operation(*args, **kwargs)
    return serialized


class StorageService:
    def __init__(self, db: Session):
        self.db = db

    def _commit(self):
        if self.db.info.get('diagnosis_transaction'):
            self.db.flush()
        else:
            self.db.commit()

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
            # Preserve shared knowledge and review history, removing only the account link.
            self.db.add(SystemLog(id=str(uuid.uuid4()), level='info', module='auth',
                message='删除账号，保留业务审核历史', details={
                    'deleted_user_id': user.id, 'username': user.username, 'role': user.role}))
            for model, field in ((Knowledge, Knowledge.created_by),
                                 (Diagnosis, Diagnosis.expert_id),
                                 (KnowledgeVersion, KnowledgeVersion.changed_by),
                                 (CaseRecord, CaseRecord.created_by),
                                 (KnowledgeSource, KnowledgeSource.created_by),
                                 (SystemLog, SystemLog.user_id)):
                self.db.query(model).filter(field == user.id).update({field: None}, synchronize_session=False)
            self._queue_file_cleanup(self.db.query(FileMeta).filter(FileMeta.user_id == user.id).all())
            self.db.delete(user)
            self.db.commit()
            self.retry_file_cleanup()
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
        query = query.order_by(desc(ChatSession.updated_at), desc(ChatSession.id))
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
            claimed = self.db.query(ChatSession).filter(ChatSession.id == session_id, or_(ChatSession.generation_token.is_(None), ChatSession.generation_started_at < datetime.utcnow() - timedelta(minutes=30))).update(
                {ChatSession.generation_token: "deleting"}, synchronize_session=False)
            if not claimed:
                self.db.rollback()
                raise HTTPException(409, "会话正在生成回答，请等待完成后删除")
            self._queue_file_cleanup(self.db.query(FileMeta).filter(FileMeta.session_id == session_id).all())
            self.db.delete(session)
            self.db.commit()
            self.retry_file_cleanup()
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
        metadata: Optional[Dict[str, Any]] = None,
        message_id: Optional[str] = None,
        generation_token: Optional[str] = None,
    ) -> Message:
        session = self.get_session(session_id)
        if session is None:
            raise ValueError("Session not found")
        # Allocate only while this generation still owns the lease (including after crash recovery).
        query = self.db.query(ChatSession).filter(ChatSession.id == session_id)
        if generation_token is not None:
            query = query.filter(ChatSession.generation_token == generation_token)
        if not query.update({ChatSession.next_message_seq: ChatSession.next_message_seq + 1}, synchronize_session=False):
            self.db.rollback()
            raise ValueError("Session deleted or generation lease expired")
        self.db.refresh(session)
        first_message = self.db.query(Message.id).filter(Message.session_id == session_id).first() is None
        message = Message(
            id=message_id or str(uuid.uuid4()),
            sequence=session.next_message_seq,
            session_id=session_id,
            role=role,
            content=content,
            reasoning_content=reasoning_content,
            message_type=message_type,
            images=images or [],
            meta=metadata or {}
        )
        self.db.add(message)
        session.updated_at = datetime.utcnow()
        if first_message:
            session.title = content[:50] + ("..." if len(content) > 50 else "")
        self._commit()
        self.db.refresh(message)

        return message

    def get_messages(self, session_id: str, limit: int = 0, through_sequence: Optional[int] = None, before_sequence: Optional[int] = None) -> List[Message]:
        query = self.db.query(Message).filter(Message.session_id == session_id)
        if before_sequence is not None:
            query = query.filter(func.coalesce(Message.sequence, 0) < before_sequence)
        if through_sequence is not None:
            query = query.filter(or_(Message.sequence.is_(None), Message.sequence <= through_sequence))
        if limit > 0:
            return list(reversed(query.order_by(func.coalesce(Message.sequence, 0).desc(), Message.created_at.desc(), Message.id.desc()).limit(limit).all()))
        return query.order_by(func.coalesce(Message.sequence, 0), Message.created_at, Message.id).all()

    def update_unreviewed_diagnosis(self, diagnosis_id: str, **values) -> bool:
        values['version'] = Diagnosis.version + 1
        query = self.db.query(Diagnosis).filter(
            Diagnosis.id == diagnosis_id, Diagnosis.expert_reviewed.is_(False))
        token = self.db.info.get('diagnosis_task_token')
        if token:
            query = query.filter(Diagnosis.task_token == token)
            values.update(task_token=None, task_started_at=None)
        count = query.update(values, synchronize_session=False)
        if not count:
            self.db.rollback()
            return False
        self._commit()
        self.db.expire_all()
        return True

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
            self._queue_file_cleanup(self.db.query(FileMeta).filter(FileMeta.session_id == session_id, FileMeta.message_id.isnot(None)).all())
            self.db.query(Message).filter(Message.session_id == session_id).delete()
            self.db.commit()
            self.retry_file_cleanup()
            return True
        except Exception:
            self.db.rollback()
            return False

    # Knowledge management
    @_serialize_knowledge_write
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

    @_serialize_knowledge_write
    def update_knowledge(self, knowledge_id: str, **kwargs) -> Optional[Knowledge]:
        knowledge = self.get_knowledge(knowledge_id)
        if knowledge is None:
            return None
        expected = kwargs.pop("expected_version", None)
        expected = knowledge.version if expected is None else expected
        changed_by = kwargs.pop("changed_by", None)
        snapshot = {name: getattr(knowledge, name) for name in (
            "title", "content", "category", "crop", "pest_disease", "source", "source_url", "author", "status")}
        try:
            count = self.db.query(Knowledge).filter(Knowledge.id == knowledge_id,
                Knowledge.version == expected).update({**kwargs, "version": expected + 1,
                "updated_at": datetime.utcnow()}, synchronize_session=False)
            if count != 1:
                self.db.rollback()
                raise HTTPException(status_code=409, detail="知识已更新，请刷新后重试")
            self.db.add(KnowledgeVersion(id=str(uuid.uuid4()), knowledge_id=knowledge_id,
                version=expected, changed_by=changed_by, **snapshot))
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise HTTPException(status_code=409, detail="知识版本冲突，请刷新后重试") from exc
        except Exception:
            self.db.rollback()
            raise
        self.db.refresh(knowledge)
        return knowledge

    def get_knowledge_versions(self, knowledge_id: str) -> List[KnowledgeVersion]:
        return self.db.query(KnowledgeVersion).filter(
            KnowledgeVersion.knowledge_id == knowledge_id
        ).order_by(desc(KnowledgeVersion.version)).all()

    def get_knowledge_version(self, version_id: str) -> Optional[KnowledgeVersion]:
        return self.db.query(KnowledgeVersion).filter(KnowledgeVersion.id == version_id).first()

    @_serialize_knowledge_write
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
            self.db.rollback()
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
            self._commit()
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
        """B7-6：带乐观锁与处理审计的反馈更新。

        - ``expected_version`` 与实际版本不符时返回 None，由调用方转 409；
        - 每次处理都向 ``meta['history']`` 追加一条审计记录（操作者/时间/新状态/回复）。
        """
        feedback = self.get_feedback(feedback_id)
        if not feedback:
            return None

        expected_version = kwargs.pop("expected_version", None)
        changed_by = kwargs.pop("changed_by", None)
        if expected_version is not None and feedback.version != expected_version:
            return None

        new_status = kwargs.get("status")
        new_reply = kwargs.get("reply")
        next_meta = None
        if new_status is not None or new_reply is not None:
            meta = dict(feedback.meta or {})
            history = list(meta.get("history") or [])
            history.append({
                "at": datetime.utcnow().isoformat() + "+00:00",
                "by": changed_by,
                "status": new_status if new_status is not None else feedback.status,
                "reply": new_reply if new_reply is not None else (feedback.reply or ""),
            })
            meta["history"] = history
            next_meta = meta

        values = {
            key: value for key, value in kwargs.items()
            if value is not None and hasattr(feedback, key)
        }
        if next_meta is not None:
            values["meta"] = next_meta
        values["version"] = (feedback.version or 0) + 1

        # 条件更新（CAS）：把版本判断下推到 SQL，避免「两个请求都读到 v1、
        # 都通过校验、后写覆盖先写」的丢失更新；不带 expected_version 时退化为普通更新。
        query = self.db.query(Feedback).filter(Feedback.id == feedback_id)
        if expected_version is not None:
            query = query.filter(Feedback.version == expected_version)
        updated_rows = query.update(values, synchronize_session=False)
        if not updated_rows:
            self.db.rollback()
            return None
        self.db.commit()
        # 条件更新绕过了 ORM 一致性维护，显式让会话丢弃旧快照再取最新值。
        self.db.expire(feedback, ["version", "meta", "status", "reply", "updated_at"])
        self.db.refresh(feedback)
        return feedback

    def get_feedback_list(self, session_id: Optional[str] = None, user_id: Optional[str] = None,
                          skip: int = 0, limit: Optional[int] = None) -> List[Feedback]:
        """B7-4：支持按用户/会话在数据库层过滤，避免全表加载后再用 Python 过滤。"""
        query = self.db.query(Feedback)
        if session_id:
            query = query.filter(Feedback.session_id == session_id)
        if user_id:
            query = query.filter(Feedback.user_id == user_id)
        query = query.order_by(desc(Feedback.created_at))
        if limit is not None:
            query = query.offset(skip).limit(limit)
        return query.all()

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
        self._queue_file_cleanup([file_meta])
        self.db.delete(file_meta)
        self.db.commit()
        self.retry_file_cleanup()
        return True

    def _queue_file_cleanup(self, files):
        for file in files:
            self.db.add(FileCleanup(id=str(uuid.uuid4()), filename=file.filename))

    def retry_file_cleanup(self, limit=100):
        from pathlib import Path
        from app.config import settings
        root = Path(settings.UPLOAD_DIR).resolve()
        for item in self.db.query(FileCleanup).limit(limit).all():
            path = (root / item.filename).resolve()
            if path.parent != root:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue  # Leave queue entry for the next maintenance run.
            self.db.delete(item)
        self.db.commit()

    # ------------------------------------------------------------------
    # TTS 产物回收（B6-1 收尾）
    # ------------------------------------------------------------------
    TTS_FILENAME_PREFIX = "tts_"

    def cleanup_tts_files(
        self,
        retention_hours: Optional[float] = None,
        max_per_user: Optional[int] = None,
        sweep_orphans: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, int]:
        """回收 TTS 合成产物，返回各类计数。

        规则（三条，互不重叠计数）：
        1) expired：文件 mtime 早于 now - retention_hours；
        2) over_quota：同一用户按 mtime 新→旧排序，超出 max_per_user 的部分；
        3) orphans：UPLOAD_DIR 下 tts_*.wav 但 FileMeta 无记录（B6-1 修复前遗留）。

        时间基准统一用**文件 mtime**而非 DB created_at：MySQL 的
        current_timestamp() 是服务器时区，SQLite 是 UTC，与本进程时钟可能差 8h，
        用 DB 时间比较会把刚合成、正在播放的音频误判为超期。

        删除统一走 file_cleanup 持久队列，删除失败的文件留在队列等下一轮，
        不会出现「记录删了、文件还在」的错位；已不存在文件只清元数据。
        """
        from pathlib import Path
        from app.config import settings

        if retention_hours is None:
            retention_hours = float(getattr(settings, "TTS_RETENTION_HOURS", 24.0))
        if max_per_user is None:
            max_per_user = int(getattr(settings, "TTS_MAX_FILES_PER_USER", 50))

        root = Path(settings.UPLOAD_DIR).resolve()
        if not root.exists():
            return {"expired": 0, "over_quota": 0, "orphans": 0, "failed": 0}

        cutoff_ts = datetime.now().timestamp() - retention_hours * 3600.0
        prefix = self.TTS_FILENAME_PREFIX

        def _safe_path(name: str):
            """只认 UPLOAD_DIR 根目录下的文件，防路径穿越。"""
            path = (root / name).resolve()
            return path if path.parent == root else None

        def _mtime(path) -> Optional[float]:
            try:
                return path.stat().st_mtime
            except OSError:
                return None

        # 只取文件名前缀匹配，LIKE 的 `_` 是通配符，必须在 Python 侧再精确判一次。
        metas = [
            m for m in self.db.query(FileMeta).filter(
                FileMeta.filename.like(f"{prefix}%")
            ).all()
            if (m.filename or "").startswith(prefix)
        ]

        expired_ids, over_quota_ids, vanished_ids = [], [], []
        per_user: Dict[str, list] = {}
        known_names = set()

        for meta in metas:
            path = _safe_path(meta.filename)
            if path is None:
                continue  # 记录指向目录外，交给人工排查，不自动删
            known_names.add(meta.filename)
            mtime = _mtime(path)
            if mtime is None:
                vanished_ids.append(meta.id)  # 文件已不在，只清元数据
                continue
            per_user.setdefault(meta.user_id, []).append((mtime, meta.id))
            if mtime < cutoff_ts:
                expired_ids.append(meta.id)

        # 超量：每用户保留最新 N 份（超期的已单独计数，不重复计入超量）
        expired_set = set(expired_ids)
        for items in per_user.values():
            items.sort(key=lambda x: x[0], reverse=True)
            for _mtime_val, meta_id in items[max_per_user:]:
                if meta_id not in expired_set:
                    over_quota_ids.append(meta_id)

        delete_ids = expired_ids + over_quota_ids
        delete_names = [m.filename for m in metas if m.id in set(delete_ids)]

        orphan_names = []
        if sweep_orphans:
            for path in root.glob(f"{prefix}*.wav"):
                if path.name in known_names or not path.is_file():
                    continue
                mtime = _mtime(path)
                if mtime is not None and mtime < cutoff_ts:
                    orphan_names.append(path.name)

        result = {
            "expired": len(expired_ids),
            "over_quota": len(over_quota_ids),
            "orphans": len(orphan_names),
            "failed": 0,
            "vanished": len(vanished_ids),
        }
        if dry_run:
            return result

        # 元数据：文件已不在的直接删；待回收的先进队列再删，保证队列先落库。
        if vanished_ids:
            self.db.query(FileMeta).filter(FileMeta.id.in_(vanished_ids)).delete(
                synchronize_session=False
            )

        pending_names = delete_names + orphan_names
        if pending_names:
            for name in pending_names:
                self.db.add(FileCleanup(id=str(uuid.uuid4()), filename=name))
            if delete_ids:
                self.db.query(FileMeta).filter(FileMeta.id.in_(delete_ids)).delete(
                    synchronize_session=False
                )
        self.db.commit()

        if pending_names:
            # 队列里可能还有历史积压，limit 按本次增量放大；删不掉的（文件被占用）
            # 会留在队列，等下一轮周期任务继续尝试。
            self.retry_file_cleanup(limit=max(100, len(pending_names)))
            result["failed"] = sum(
                1 for item in self.db.query(FileCleanup).all()
                if item.filename in set(pending_names)
            )

        return result

    # Favorites
    def create_favorite(self, **kwargs) -> Favorite:
        favorite = Favorite(id=str(uuid.uuid4()), **kwargs)
        self.db.add(favorite)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            existing = self.get_favorite_by_item(kwargs["user_id"], kwargs["item_type"], kwargs.get("item_id"))
            if existing is None:
                raise
            return existing
        self.db.refresh(favorite)
        return favorite

    def get_favorites(self, user_id: str, item_type: Optional[str] = None,
                      skip: int = 0, limit: int = 50) -> List[Favorite]:
        # B7-11：分页读取，避免一次性加载全部收藏。
        query = self.db.query(Favorite).filter(Favorite.user_id == user_id)
        if item_type:
            query = query.filter(Favorite.item_type == item_type)
        return query.order_by(desc(Favorite.created_at)).offset(skip).limit(limit).all()

    def count_favorites(self, user_id: str) -> int:
        """B7-11：用于累计配额检查。"""
        return self.db.query(func.count(Favorite.id)).filter(Favorite.user_id == user_id).scalar() or 0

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
