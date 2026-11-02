from sqlalchemy import Column, String, Text, DateTime, JSON, ForeignKey, Integer, Boolean, Float, UniqueConstraint, Index
from sqlalchemy.sql import func
from app.database import Base

# JSON values are replaced as a whole on updates; nested in-place edits require
# explicit reassignment (or flag_modified). Callable defaults avoid shared objects.


class User(Base):
    __tablename__ = "users"

    id = Column(String(36), primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    auth_version = Column(Integer, nullable=False, default=0, server_default="0")
    email = Column(String(255), unique=True, index=True, nullable=True)
    phone = Column(String(20), unique=True, index=True, nullable=True)
    wechat_openid = Column(String(100), unique=True, index=True, nullable=True)
    role = Column(String(20), default="user")  # user, expert, admin
    avatar = Column(String(500))
    region = Column(String(100))
    crops = Column(JSON, default=list)
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = (Index("ix_sessions_user_updated", "user_id", "updated_at", "id"),
        Index("ix_sessions_user_type_updated", "user_id", "session_type", "updated_at", "id"),)

    id = Column(String(36), primary_key=True, index=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title = Column(String(200), default="新会话")
    session_type = Column(String(20), default="chat")  # chat, diagnosis, image
    status = Column(String(20), default="active")  # active, completed, archived
    generation_token = Column(String(36), nullable=True)
    generation_started_at = Column(DateTime, nullable=True)
    next_message_seq = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("ix_messages_session_sequence", "session_id", "sequence", "created_at", "id"),)

    id = Column(String(36), primary_key=True, index=True)
    sequence = Column(Integer, nullable=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
    role = Column(String(20), nullable=False)  # user, assistant, system
    content = Column(Text, nullable=False)
    reasoning_content = Column(Text)
    message_type = Column(String(20), default="text")  # text, image, audio, diagnosis
    images = Column(JSON, default=list)
    meta = Column("metadata", JSON, default=dict)  # citations, confidence, sources
    created_at = Column(DateTime, default=func.current_timestamp())


class Knowledge(Base):
    __tablename__ = "knowledge"

    id = Column(String(36), primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), nullable=False)  # disease, pest, crop, treatment, prevention
    crop = Column(String(100))
    pest_disease = Column(String(100))
    source = Column(String(200))
    source_url = Column(String(500))
    author = Column(String(100))
    status = Column(String(20), default="draft")  # draft, published, archived
    version = Column(Integer, default=1)
    view_count = Column(Integer, default=0)
    created_by = Column(String(36), ForeignKey("users.id"))
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class KnowledgeVersion(Base):
    """知识条目历史快照，用于审核追溯和必要时恢复内容。"""
    __tablename__ = "knowledge_versions"
    __table_args__ = (UniqueConstraint("knowledge_id", "version", name="uq_knowledge_version"),)

    id = Column(String(36), primary_key=True, index=True)
    knowledge_id = Column(String(36), ForeignKey("knowledge.id", ondelete="CASCADE"), nullable=False)
    version = Column(Integer, nullable=False)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    category = Column(String(50), nullable=False)
    crop = Column(String(100))
    pest_disease = Column(String(100))
    source = Column(String(200))
    source_url = Column(String(500))
    author = Column(String(100))
    status = Column(String(20), nullable=False)
    changed_by = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=func.current_timestamp())


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    id = Column(String(36), primary_key=True, index=True)
    knowledge_id = Column(String(36), ForeignKey("knowledge.id", ondelete="CASCADE"), nullable=False)
    chunk_index = Column(Integer, nullable=False)
    content = Column(Text, nullable=False)
    embedding = Column(Text)  # Store as JSON string
    meta = Column("metadata", JSON, default=dict)
    created_at = Column(DateTime, default=func.current_timestamp())


class Diagnosis(Base):
    __tablename__ = "diagnosis"

    id = Column(String(36), primary_key=True, index=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    crop = Column(String(100))
    symptoms = Column(JSON, default=list)  # User described symptoms
    images = Column(JSON, default=list)  # Uploaded images
    conditions = Column(Text, default="")
    medications = Column(Text, default="")
    questions = Column(JSON, default=list)
    round = Column(Integer, default=1)
    version = Column(Integer, nullable=False, default=1)
    image_analysis = Column(JSON, default=dict)  # Vision model results
    candidate_diseases = Column(JSON, default=list)  # Candidate diseases with confidence
    # AI 综合诊断可能包含较长的 Markdown 诊断与建议。
    final_diagnosis = Column(Text)
    task_token = Column(String(36), nullable=True)
    task_started_at = Column(DateTime, nullable=True)
    ai_diagnosis = Column(Text)  # 专家首次审核前的不可变初诊快照
    confidence = Column(Float)  # 0-1
    treatment_advice = Column(Text)
    prevention_advice = Column(Text)
    status = Column(String(20), default="pending")  # pending, in_progress, completed, reviewed
    expert_reviewed = Column(Boolean, default=False)
    expert_id = Column(String(36), ForeignKey("users.id"))
    expert_notes = Column(Text)
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class Feedback(Base):
    __tablename__ = "feedback"

    id = Column(String(36), primary_key=True, index=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    message_id = Column(String(36), ForeignKey("messages.id", ondelete="CASCADE"))
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"))
    rating = Column(Integer)  # 1-5
    category = Column(String(50))  # accuracy, completeness, relevance, helpfulness
    comment = Column(Text)
    status = Column(String(20), default="submitted")  # submitted, reviewing, resolved
    reply = Column(Text, default="")
    # B7-6：乐观锁版本号 + 处理审计历史（meta['history']）。
    version = Column(Integer, nullable=False, default=1, server_default="1")
    meta = Column("metadata", JSON, default=dict)
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class LearningSample(Base):
    __tablename__ = 'learning_samples'
    __table_args__ = (UniqueConstraint('user_id', 'source_key', name='uq_learning_owner_source'),)

    id = Column(String(36), primary_key=True)
    user_id = Column(String(36), ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    source_key = Column(String(100), nullable=False)
    kind = Column(String(12), nullable=False)
    priority = Column(Integer, nullable=False, default=50)
    question = Column(Text, default='')
    proposed_answer = Column(Text, default='')
    corrected_answer = Column(Text, default='')
    file_id = Column(String(36), ForeignKey('file_meta.id', ondelete='CASCADE'))
    crop = Column(String(100), default='')
    disease = Column(String(100), default='')
    source_url = Column(String(500), default='')
    status = Column(String(20), nullable=False, default='pending', index=True)
    consent = Column(Boolean, nullable=False, default=False)
    privacy_checked = Column(Boolean, nullable=False, default=False)
    version = Column(Integer, nullable=False, default=1)
    reviewer_id = Column(String(36), ForeignKey('users.id', ondelete='SET NULL'))
    review_note = Column(Text, default='')
    knowledge_id = Column(String(36), ForeignKey('knowledge.id', ondelete='SET NULL'))
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class UserSettings(Base):
    __tablename__ = "user_settings"

    id = Column(String(36), primary_key=True, index=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    settings = Column(JSON, default=dict)
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class FileMeta(Base):
    __tablename__ = "file_meta"

    id = Column(String(36), primary_key=True, index=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"))
    message_id = Column(String(36), ForeignKey("messages.id", ondelete="CASCADE"))
    filename = Column(String(255), nullable=False)
    original_name = Column(String(255))
    file_type = Column(String(50))
    file_size = Column(String(50))
    file_path = Column(String(500))
    created_at = Column(DateTime, default=func.current_timestamp())


class SystemLog(Base):
    __tablename__ = "system_logs"

    id = Column(String(36), primary_key=True, index=True)
    level = Column(String(20))  # info, warning, error
    module = Column(String(50))
    message = Column(Text)
    details = Column(JSON, default=dict)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=func.current_timestamp())


class Favorite(Base):
    """用户收藏:常见病虫害、重要回答、防治知识。"""
    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "item_type", "item_id", name="uq_favorite_item"),
        Index("ix_favorites_user_created", "user_id", "created_at"),
        Index("ix_favorites_user_type_created", "user_id", "item_type", "created_at"),)

    id = Column(String(36), primary_key=True, index=True)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    item_type = Column(String(20), nullable=False)  # message, knowledge, diagnosis
    item_id = Column(String(36))
    title = Column(String(200))
    content = Column(Text)
    meta = Column("metadata", JSON, default=dict)
    created_at = Column(DateTime, default=func.current_timestamp())


class KnowledgeSource(Base):
    """知识来源管理:权威机构、文献、网站等。"""
    __tablename__ = "knowledge_sources"

    id = Column(String(36), primary_key=True, index=True)
    name = Column(String(200), nullable=False)
    url = Column(String(500))
    publisher = Column(String(200))  # 发布机构
    description = Column(Text)
    reliability = Column(Integer, default=3)  # 1-5 可信度
    created_by = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class CaseRecord(Base):
    """农业病虫害案例库:AI初诊→用户反馈→专家修正后的高质量案例。"""
    __tablename__ = "case_records"

    id = Column(String(36), primary_key=True, index=True)
    source_diagnosis_id = Column(String(36), ForeignKey("diagnosis.id", ondelete="SET NULL"))
    review_key = Column(String(36), unique=True, nullable=True)
    question = Column(Text)
    crop = Column(String(100))
    images = Column(JSON, default=list)
    symptoms = Column(JSON, default=list)
    ai_diagnosis = Column(Text)
    expert_diagnosis = Column(Text)
    final_result = Column(Text)
    treatment_result = Column(Text)
    status = Column(String(20), default="draft")  # draft, published, archived
    created_by = Column(String(36), ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=func.current_timestamp())
    updated_at = Column(DateTime, default=func.current_timestamp(), onupdate=func.current_timestamp())


class FileCleanup(Base):
    """Durable deletion queue; intentionally independent of parent foreign keys."""
    __tablename__ = "file_cleanup"
    id = Column(String(36), primary_key=True)
    filename = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=func.current_timestamp())


class AuthBudget(Base):
    __tablename__ = "auth_budgets"
    key = Column(String(64), primary_key=True)
    hits = Column(Integer, nullable=False, default=0)
    expires_at = Column(DateTime, nullable=False, index=True)


class SmsChallenge(Base):
    __tablename__ = "sms_challenges"
    key = Column(String(64), primary_key=True)
    code_hash = Column(String(64), nullable=False)
    delivery_token = Column(String(36), nullable=False)
    attempts = Column(Integer, nullable=False, default=0)
    sent_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)


class RevokedToken(Base):
    __tablename__ = "revoked_tokens"
    digest = Column(String(64), primary_key=True)
    expires_at = Column(DateTime, nullable=False, index=True)


class ChatTurn(Base):
    __tablename__ = "chat_turns"
    __table_args__ = (UniqueConstraint("session_id", "request_id", name="uq_chat_turn_request"),)
    id = Column(String(36), primary_key=True)
    session_id = Column(String(36), ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    request_id = Column(String(36), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    status = Column(String(20), nullable=False, default="running")
    result = Column(JSON, nullable=True)


class RegistrationInvitation(Base):
    __tablename__ = "registration_invitations"
    digest = Column(String(64), primary_key=True)
    username = Column(String(50), nullable=False)
    email = Column(String(255), nullable=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    consumed_at = Column(DateTime, nullable=True)
