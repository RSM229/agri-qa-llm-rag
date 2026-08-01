"""
农产品病虫害智能问答系统 - API模块
"""

from .auth import auth_bp
from .user import user_bp
from .recognition import recognition_bp
from .qa import qa_bp
from .knowledge import knowledge_bp
from .history import history_bp
from .feedback import feedback_bp

__all__ = [
    'auth_bp',
    'user_bp', 
    'recognition_bp',
    'qa_bp',
    'knowledge_bp',
    'history_bp',
    'feedback_bp'
]