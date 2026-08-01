"""
农产品病虫害智能问答系统 - MySQL数据库工具
"""

from datetime import datetime
from typing import Dict, List, Optional, Any
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import Column, Integer, String, DateTime, Text, Float, ForeignKey, JSON, Boolean
from sqlalchemy.orm import DeclarativeBase, relationship, Session
from sqlalchemy.sql import func
import uuid
import logging

logger = logging.getLogger(__name__)

# 基础模型类
class Base(DeclarativeBase):
    pass

# 全局SQLAlchemy实例
db = SQLAlchemy(model_class=Base)

# 数据模型类
class User(Base):
    """用户模型"""
    __tablename__ = 'users'
    
    user_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    phone = Column(String(20), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(20), nullable=False, default='farmer')
    nickname = Column(String(50), nullable=True)
    avatar_url = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    last_login = Column(DateTime, nullable=True)
    create_time = Column(DateTime, default=datetime.now, nullable=False)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)
    
    # 关系
    user_images = relationship("UserImage", back_populates="user", cascade="all, delete-orphan")
    recognition_records = relationship("RecognitionRecord", back_populates="user", cascade="all, delete-orphan")
    qa_records = relationship("QARecord", back_populates="user", cascade="all, delete-orphan")
    feedbacks = relationship("Feedback", back_populates="user", cascade="all, delete-orphan")
    
    def set_password(self, password):
        """设置密码"""
        from werkzeug.security import generate_password_hash
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        """验证密码"""
        from werkzeug.security import check_password_hash
        if not self.password_hash:
            return False
        return check_password_hash(self.password_hash, password)
    
    def to_dict(self):
        """转换为字典"""
        return {
            'userId': self.user_id,
            'phone': self.phone,
            'role': self.role,
            'nickname': self.nickname,
            'avatarUrl': self.avatar_url,
            'isActive': self.is_active,
            'lastLogin': self.last_login.isoformat() if self.last_login else None,
            'createTime': self.create_time.isoformat(),
            'updateTime': self.update_time.isoformat()
        }


class UserImage(Base):
    """用户上传图片模型"""
    __tablename__ = 'user_images'
    
    image_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey('users.user_id'), nullable=False)
    image_url = Column(Text, nullable=False)
    crop_type = Column(String(50), nullable=True)
    image_size = Column(Integer, nullable=True)
    image_format = Column(String(10), nullable=True)
    upload_time = Column(DateTime, default=datetime.now, nullable=False)
    
    # 关系
    user = relationship("User", back_populates="user_images")
    recognition_records = relationship("RecognitionRecord", back_populates="image")
    
    def to_dict(self):
        return {
            'imageId': self.image_id,
            'userId': self.user_id,
            'imageUrl': self.image_url,
            'cropType': self.crop_type,
            'imageSize': self.image_size,
            'imageFormat': self.image_format,
            'uploadTime': self.upload_time.isoformat()
        }


class RecognitionRecord(Base):
    """识别记录模型"""
    __tablename__ = 'recognition_records'
    
    record_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey('users.user_id'), nullable=False)
    image_id = Column(String(36), ForeignKey('user_images.image_id'), nullable=False)
    disease_id = Column(String(36), ForeignKey('knowledge.knowledge_id'), nullable=True)
    confidence = Column(Float, nullable=True)
    recognition_time = Column(DateTime, default=datetime.now, nullable=False)
    
    # 关系
    user = relationship("User", back_populates="recognition_records")
    image = relationship("UserImage", back_populates="recognition_records")
    disease = relationship("Knowledge", back_populates="recognition_records")
    
    def to_dict(self):
        return {
            'recordId': self.record_id,
            'userId': self.user_id,
            'imageId': self.image_id,
            'diseaseId': self.disease_id,
            'confidence': self.confidence,
            'recognitionTime': self.recognition_time.isoformat()
        }


class QARecord(Base):
    """问答记录模型"""
    __tablename__ = 'qa_records'
    
    qa_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey('users.user_id'), nullable=False)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    knowledge_id = Column(String(36), ForeignKey('knowledge.knowledge_id'), nullable=True)
    qa_time = Column(DateTime, default=datetime.now, nullable=False)
    
    # 关系
    user = relationship("User", back_populates="qa_records")
    knowledge = relationship("Knowledge", back_populates="qa_records")
    
    def to_dict(self):
        return {
            'qaId': self.qa_id,
            'userId': self.user_id,
            'question': self.question,
            'answer': self.answer,
            'knowledgeId': self.knowledge_id,
            'qaTime': self.qa_time.isoformat()
        }


class Knowledge(Base):
    """知识库模型"""
    __tablename__ = 'knowledge'
    
    knowledge_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    disease_name = Column(String(100), nullable=False, index=True)
    description = Column(Text, nullable=False)
    treatments = Column(JSON, nullable=False)
    images = Column(JSON, nullable=True)
    category = Column(String(50), nullable=False, index=True)
    severity = Column(String(20), nullable=False)
    version = Column(String(20), default='1.0', nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    create_time = Column(DateTime, default=datetime.now, nullable=False)
    update_time = Column(DateTime, default=datetime.now, onupdate=datetime.now, nullable=False)
    
    # 关系
    recognition_records = relationship("RecognitionRecord", back_populates="disease")
    qa_records = relationship("QARecord", back_populates="knowledge")
    
    def to_dict(self):
        import json
        
        # 确保JSON字段正确序列化
        treatments_data = self.treatments
        if isinstance(treatments_data, str):
            try:
                # 如果是字符串，尝试解析为JSON
                treatments_data = json.loads(treatments_data)
            except (json.JSONDecodeError, TypeError):
                # 如果解析失败，保持原样或设置为空列表
                treatments_data = []
        
        images_data = self.images
        if isinstance(images_data, str):
            try:
                # 如果是字符串，尝试解析为JSON
                images_data = json.loads(images_data)
            except (json.JSONDecodeError, TypeError):
                # 如果解析失败，保持原样或设置为空列表
                images_data = []
        
        return {
            'knowledgeId': self.knowledge_id,
            'diseaseName': self.disease_name,
            'description': self.description,
            'treatments': treatments_data,
            'images': images_data,
            'category': self.category,
            'severity': self.severity,
            'version': self.version,
            'isActive': self.is_active,
            'createTime': self.create_time.isoformat(),
            'updateTime': self.update_time.isoformat()
        }


class Feedback(Base):
    """反馈模型"""
    __tablename__ = 'feedbacks'
    
    feedback_id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String(36), ForeignKey('users.user_id'), nullable=False)
    record_id = Column(String(36), nullable=False)  # 可以是识别记录ID或问答记录ID
    rating = Column(Integer, nullable=False)
    content = Column(Text, nullable=True)
    feedback_time = Column(DateTime, default=datetime.now, nullable=False)
    
    # 关系
    user = relationship("User", back_populates="feedbacks")
    
    def to_dict(self):
        return {
            'feedbackId': self.feedback_id,
            'userId': self.user_id,
            'recordId': self.record_id,
            'rating': self.rating,
            'content': self.content,
            'feedbackTime': self.feedback_time.isoformat()
        }


# 数据访问函数
def get_user_by_phone(phone: str) -> Optional[User]:
    """根据手机号获取用户"""
    try:
        session = db.session
        user = session.query(User).filter(User.phone == phone).first()
        return user
    except Exception as e:
        logger.error(f"获取用户失败: {e}")
        return None


def create_user(user_data: Dict) -> User:
    """创建用户"""
    try:
        session = db.session
        user = User(**user_data)
        session.add(user)
        session.commit()
        session.refresh(user)
        return user
    except Exception as e:
        logger.error(f"创建用户失败: {e}")
        db.session.rollback()
        raise


def update_user_last_login(user_id: str):
    """更新用户最后登录时间"""
    try:
        session = db.session
        user = session.query(User).filter(User.user_id == user_id).first()
        if user:
            user.last_login = datetime.now()
            session.commit()
    except Exception as e:
        logger.error(f"更新用户最后登录时间失败: {e}")
        db.session.rollback()


def get_knowledge_by_id(knowledge_id: str) -> Optional[Knowledge]:
    """根据ID获取知识"""
    try:
        session = db.session
        knowledge = session.query(Knowledge).filter(Knowledge.knowledge_id == knowledge_id).first()
        return knowledge
    except Exception as e:
        logger.error(f"获取知识失败: {e}")
        return None


def get_all_knowledge() -> List[Knowledge]:
    """获取所有知识"""
    try:
        session = db.session
        knowledge_list = session.query(Knowledge).filter(Knowledge.is_active == True).all()
        return knowledge_list
    except Exception as e:
        logger.error(f"获取知识列表失败: {e}")
        return []


def create_knowledge(knowledge_data: Dict) -> Knowledge:
    """创建知识库记录"""
    try:
        session = db.session
        knowledge = Knowledge(**knowledge_data)
        session.add(knowledge)
        session.commit()
        session.refresh(knowledge)
        return knowledge
    except Exception as e:
        logger.error(f"创建知识库记录失败: {e}")
        db.session.rollback()
        raise


def update_knowledge(knowledge_id: str, update_data: Dict) -> Optional[Knowledge]:
    """更新知识库记录"""
    try:
        session = db.session
        knowledge = session.query(Knowledge).filter(Knowledge.knowledge_id == knowledge_id).first()
        if not knowledge:
            return None
        
        # 更新字段
        for key, value in update_data.items():
            if hasattr(knowledge, key):
                setattr(knowledge, key, value)
        
        knowledge.update_time = datetime.now()
        session.commit()
        session.refresh(knowledge)
        return knowledge
    except Exception as e:
        logger.error(f"更新知识库记录失败: {e}")
        db.session.rollback()
        return None


def delete_knowledge(knowledge_id: str) -> bool:
    """删除知识库记录（软删除）"""
    try:
        session = db.session
        knowledge = session.query(Knowledge).filter(Knowledge.knowledge_id == knowledge_id).first()
        if not knowledge:
            return False
        
        knowledge.is_active = False
        knowledge.update_time = datetime.now()
        session.commit()
        return True
    except Exception as e:
        logger.error(f"删除知识库记录失败: {e}")
        db.session.rollback()
        return False


def search_knowledge(keyword: str, category: str = None, severity: str = None,
                   page: int = 1, page_size: int = 10) -> tuple:
    """搜索知识库记录"""
    try:
        session = db.session
        query = session.query(Knowledge).filter(Knowledge.is_active == True)
        
        # 添加搜索条件
        if keyword:
            query = query.filter(
                db.or_(
                    Knowledge.disease_name.contains(keyword),
                    Knowledge.description.contains(keyword)
                )
            )
        
        # 添加筛选条件
        if category:
            query = query.filter(Knowledge.category == category)
        if severity:
            query = query.filter(Knowledge.severity == severity)
        
        # 计算总数
        total = query.count()
        
        # 分页查询
        offset = (page - 1) * page_size
        knowledge_list = query.order_by(Knowledge.create_time.desc()).offset(offset).limit(page_size).all()
        
        return knowledge_list, total
    except Exception as e:
        logger.error(f"搜索知识库记录失败: {e}")
        return [], 0


def get_knowledge_categories() -> List[Dict]:
    """获取知识库分类统计"""
    try:
        session = db.session
        categories = session.query(Knowledge.category).filter(Knowledge.is_active == True).distinct().all()
        
        category_stats = []
        for category in categories:
            count = session.query(Knowledge).filter(
                Knowledge.category == category[0],
                Knowledge.is_active == True
            ).count()
            category_stats.append({
                'category': category[0],
                'count': count
            })
        
        return category_stats
    except Exception as e:
        logger.error(f"获取知识库分类统计失败: {e}")
        return []


def get_knowledge_statistics() -> Dict:
    """获取知识库统计信息"""
    try:
        session = db.session
        
        # 总数统计
        total_count = session.query(Knowledge).filter(Knowledge.is_active == True).count()
        
        # 按分类统计
        category_stats = {}
        categories = session.query(Knowledge.category).filter(Knowledge.is_active == True).distinct().all()
        for category in categories:
            count = session.query(Knowledge).filter(
                Knowledge.category == category[0],
                Knowledge.is_active == True
            ).count()
            category_stats[category[0]] = count
        
        # 按严重程度统计
        severity_stats = {}
        severities = session.query(Knowledge.severity).filter(Knowledge.is_active == True).distinct().all()
        for severity in severities:
            count = session.query(Knowledge).filter(
                Knowledge.severity == severity[0],
                Knowledge.is_active == True
            ).count()
            severity_stats[severity[0]] = count
        
        return {
            'totalCount': total_count,
            'categoryStats': category_stats,
            'severityStats': severity_stats
        }
    except Exception as e:
        logger.error(f"获取知识库统计信息失败: {e}")
        return {
            'totalCount': 0,
            'categoryStats': {},
            'severityStats': {}
        }


def create_qa_record(qa_data: Dict) -> QARecord:
    """创建问答记录"""
    try:
        session = db.session
        qa_record = QARecord(**qa_data)
        session.add(qa_record)
        session.commit()
        session.refresh(qa_record)
        return qa_record
    except Exception as e:
        logger.error(f"创建问答记录失败: {e}")
        db.session.rollback()
        raise


def create_user_image(image_data: Dict) -> UserImage:
    """创建用户图片"""
    try:
        session = db.session
        user_image = UserImage(**image_data)
        session.add(user_image)
        session.commit()
        session.refresh(user_image)
        return user_image
    except Exception as e:
        logger.error(f"创建用户图片失败: {e}")
        db.session.rollback()
        raise


def create_recognition_record(record_data: Dict) -> RecognitionRecord:
    """创建识别记录"""
    try:
        session = db.session
        record = RecognitionRecord(**record_data)
        session.add(record)
        session.commit()
        session.refresh(record)
        return record
    except Exception as e:
        logger.error(f"创建识别记录失败: {e}")
        db.session.rollback()
        raise


def create_feedback(feedback_data: Dict) -> Feedback:
    """创建反馈"""
    try:
        session = db.session
        feedback = Feedback(**feedback_data)
        session.add(feedback)
        session.commit()
        session.refresh(feedback)
        return feedback
    except Exception as e:
        logger.error(f"创建反馈失败: {e}")
        db.session.rollback()
        raise


def get_user_images(user_id: str, page: int = 1, page_size: int = 10) -> List[UserImage]:
    """获取用户图片列表"""
    try:
        session = db.session
        offset = (page - 1) * page_size
        images = session.query(UserImage).filter(UserImage.user_id == user_id)\
            .order_by(UserImage.upload_time.desc())\
            .offset(offset).limit(page_size).all()
        return images
    except Exception as e:
        logger.error(f"获取用户图片列表失败: {e}")
        return []


def get_user_recognition_records(user_id: str, page: int = 1, page_size: int = 10) -> List[RecognitionRecord]:
    """获取用户识别记录列表"""
    try:
        session = db.session
        offset = (page - 1) * page_size
        records = session.query(RecognitionRecord).filter(RecognitionRecord.user_id == user_id)\
            .order_by(RecognitionRecord.recognition_time.desc())\
            .offset(offset).limit(page_size).all()
        return records
    except Exception as e:
        logger.error(f"获取用户识别记录列表失败: {e}")
        return []


def get_user_qa_records(user_id: str, page: int = 1, page_size: int = 10) -> List[QARecord]:
    """获取用户问答记录列表"""
    try:
        session = db.session
        offset = (page - 1) * page_size
        records = session.query(QARecord).filter(QARecord.user_id == user_id)\
            .order_by(QARecord.qa_time.desc())\
            .offset(offset).limit(page_size).all()
        return records
    except Exception as e:
        logger.error(f"获取用户问答记录列表失败: {e}")
        return []


def get_user_feedbacks(user_id: str, page: int = 1, page_size: int = 10) -> List[Feedback]:
    """获取用户反馈列表"""
    try:
        session = db.session
        offset = (page - 1) * page_size
        feedbacks = session.query(Feedback).filter(Feedback.user_id == user_id)\
            .order_by(Feedback.feedback_time.desc())\
            .offset(offset).limit(page_size).all()
        return feedbacks
    except Exception as e:
        logger.error(f"获取用户反馈列表失败: {e}")
        return []


def init_db(app):
    """初始化数据库"""
    try:
        # 初始化SQLAlchemy
        db.init_app(app)
        
        # 创建所有表
        with app.app_context():
            db.create_all()
            
            # 初始化示例数据
            init_sample_data()
            
            logger.info("MySQL数据库初始化完成")
            
    except Exception as e:
        logger.error(f"数据库初始化失败: {e}")
        raise


def init_sample_data():
    """初始化示例数据"""
    try:
        session = db.session
        
        # 创建默认管理员账户
        admin_user = session.query(User).filter(User.phone == 'admin').first()
        if not admin_user:
            admin_user = User(
                phone='admin',
                nickname='系统管理员',
                role='admin',
                is_active=True
            )
            admin_user.set_password('admin123')
            session.add(admin_user)
            logger.info("默认管理员账户创建成功")
        
        # 创建默认农业专家账户
        expert_user = session.query(User).filter(User.phone == 'expert').first()
        if not expert_user:
            expert_user = User(
                phone='expert',
                nickname='农业专家',
                role='expert',
                is_active=True
            )
            expert_user.set_password('expert123')
            session.add(expert_user)
            logger.info("默认农业专家账户创建成功")
        
        # 创建示例知识库数据
        knowledge_count = session.query(Knowledge).count()
        if knowledge_count == 0:
            sample_knowledge = [
                Knowledge(
                    disease_name='稻瘟病',
                    description='稻瘟病是由稻瘟病菌引起的真菌性病害，主要危害水稻叶片、茎秆和穗部。',
                    treatments=[
                        {
                            'type': 'chemical',
                            'name': '三环唑',
                            'description': '每亩用20%三环唑可湿性粉剂100克，兑水50公斤喷雾。',
                            'timing': '发病初期使用，7-10天一次，连续2-3次。'
                        },
                        {
                            'type': 'biological',
                            'name': '枯草芽孢杆菌',
                            'description': '每亩用10亿活芽孢/克枯草芽孢杆菌可湿性粉剂100克，兑水50公斤喷雾。',
                            'timing': '发病前或发病初期使用，7天一次。'
                        }
                    ],
                    category='真菌性病害',
                    severity='高'
                ),
                Knowledge(
                    disease_name='稻飞虱',
                    description='稻飞虱是水稻的主要害虫之一，以吸食水稻汁液为生，可导致水稻枯死。',
                    treatments=[
                        {
                            'type': 'chemical',
                            'name': '吡虫啉',
                            'description': '每亩用10%吡虫啉可湿性粉剂20克，兑水50公斤喷雾。',
                            'timing': '害虫发生初期，7-10天一次。'
                        },
                        {
                            'type': 'agricultural',
                            'name': '农业防治',
                            'description': '合理密植，避免过量施氮肥，保持田间通风透光。',
                            'timing': '水稻种植前和生长期。'
                        }
                    ],
                    category='虫害',
                    severity='中'
                )
            ]
            
            for knowledge_data in sample_knowledge:
                session.add(knowledge_data)
            
            logger.info("示例知识库数据创建成功")
        
        session.commit()
        
    except Exception as e:
        logger.error(f"初始化示例数据失败: {e}")
        db.session.rollback()
        raise