"""
农产品病虫害智能问答系统 - 配置文件
"""

import os
from datetime import timedelta


class Config:
    """基础配置类"""
    
    # 基础配置
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-change-in-production'
    
    # MySQL数据库配置
    MYSQL_HOST = os.environ.get('MYSQL_HOST') or 'localhost'
    MYSQL_PORT = os.environ.get('MYSQL_PORT') or '3306'
    MYSQL_USER = os.environ.get('MYSQL_USER') or 'root'
    MYSQL_PASSWORD = os.environ.get('MYSQL_PASSWORD') or 'password'
    MYSQL_DATABASE = os.environ.get('MYSQL_DATABASE') or 'agricultural_disease_qa'
    
    # 默认使用SQLite，如果环境变量指定了MySQL才使用MySQL
    use_mysql = os.environ.get('USE_MYSQL', '').lower() in ['true', '1', 'yes']
    
    if use_mysql:
        try:
            import pymysql
            # 使用MySQL
            SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
                f'mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}?charset=utf8mb4'
            print("使用MySQL数据库")
        except ImportError:
            print("未安装pymysql，回退到SQLite")
            SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
                'sqlite:///agricultural_disease_qa.db'
    else:
        # 默认使用SQLite
        SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
            'sqlite:///agricultural_disease_qa.db'
        print("使用SQLite数据库")
    
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # 根据数据库类型设置不同的引擎选项
    if use_mysql and 'mysql' in SQLALCHEMY_DATABASE_URI:
        SQLALCHEMY_ENGINE_OPTIONS = {
            'pool_pre_ping': True,
            'pool_recycle': 3600,
            'pool_size': 10,
            'max_overflow': 20
        }
    else:
        # SQLite不支持连接池
        SQLALCHEMY_ENGINE_OPTIONS = {}
    
    # JWT配置
    JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY') or 'jwt-secret-string'
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=24)
    JWT_REFRESH_TOKEN_EXPIRES = timedelta(days=30)
    
    # 文件上传配置
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB
    UPLOAD_FOLDER = os.environ.get('UPLOAD_FOLDER') or 'uploads'
    ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif'}
    
    # Redis配置
    REDIS_URL = os.environ.get('REDIS_URL') or 'redis://localhost:6379/0'
    REDIS_PASSWORD = os.environ.get('REDIS_PASSWORD')
    
    # AI服务配置
    AI_IMAGE_RECOGNITION_URL = os.environ.get('AI_IMAGE_RECOGNITION_URL') or \
        'http://localhost:5001/api/v1/image-recognition'
    AI_QA_SERVICE_URL = os.environ.get('AI_QA_SERVICE_URL') or \
        'http://localhost:5002/api/v1/qa'
    
    # DeepSeek API配置
    DEEPSEEK_API_KEY = os.environ.get('DEEPSEEK_API_KEY') or 'sk-e06b9de363ad40a0a9bd7f2002213270'
    
    # Qwen-2.5-VL模型配置
    QWEN_MODEL_NAME = os.environ.get('QWEN_MODEL_NAME') or 'Qwen/Qwen2.5-VL-7B-Instruct'
    QWEN_MODEL_PATH = os.environ.get('QWEN_MODEL_PATH')
    QWEN_DEVICE = os.environ.get('QWEN_DEVICE') or 'cuda' if os.environ.get('CUDA_VISIBLE_DEVICES') else 'cpu'
    QWEN_MAX_TOKENS = int(os.environ.get('QWEN_MAX_TOKENS', 1024))
    QWEN_TEMPERATURE = float(os.environ.get('QWEN_TEMPERATURE', 0.7))
    QWEN_TOP_P = float(os.environ.get('QWEN_TOP_P', 0.9))
    QWEN_USE_LOCAL_MODEL = os.environ.get('QWEN_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    
    # Qwen3-VL模型配置
    QWEN3_MODEL_NAME = os.environ.get('QWEN3_MODEL_NAME') or 'Qwen/Qwen-VL-Chat'
    QWEN3_MODEL_PATH = os.environ.get('QWEN3_MODEL_PATH') or './models/qwen3-vl'
    QWEN3_DEVICE = os.environ.get('QWEN3_DEVICE') or 'cuda' if os.environ.get('CUDA_VISIBLE_DEVICES') else 'cpu'
    QWEN3_MAX_TOKENS = int(os.environ.get('QWEN3_MAX_TOKENS', 1024))
    QWEN3_TEMPERATURE = float(os.environ.get('QWEN3_TEMPERATURE', 0.7))
    QWEN3_TOP_P = float(os.environ.get('QWEN3_TOP_P', 0.9))
    QWEN3_USE_LOCAL_MODEL = os.environ.get('QWEN3_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    
    # Deepseek-VL模型配置
    DEEPSEEK_MODEL_NAME = os.environ.get('DEEPSEEK_MODEL_NAME') or 'zamal/Deepseek-VL-1.3b-chat-4bit'
    DEEPSEEK_MODEL_PATH = os.environ.get('DEEPSEEK_MODEL_PATH') or './models/deepseek-vl'
    DEEPSEEK_DEVICE = os.environ.get('DEEPSEEK_DEVICE') or 'cuda' if os.environ.get('CUDA_VISIBLE_DEVICES') else 'cpu'
    DEEPSEEK_MAX_TOKENS = int(os.environ.get('DEEPSEEK_MAX_TOKENS', 1024))
    DEEPSEEK_TEMPERATURE = float(os.environ.get('DEEPSEEK_TEMPERATURE', 0.7))
    DEEPSEEK_TOP_P = float(os.environ.get('DEEPSEEK_TOP_P', 0.9))
    DEEPSEEK_USE_LOCAL_MODEL = os.environ.get('DEEPSEEK_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    
    # ERNIE-VL模型配置
    ERNIE_MODEL_NAME = os.environ.get('ERNIE_MODEL_NAME') or 'PaddlePaddle/ERNIE-ViL-2.0'
    ERNIE_MODEL_PATH = os.environ.get('ERNIE_MODEL_PATH') or './models/ernie-vl'
    ERNIE_DEVICE = os.environ.get('ERNIE_DEVICE') or 'cuda' if os.environ.get('CUDA_VISIBLE_DEVICES') else 'cpu'
    ERNIE_MAX_TOKENS = int(os.environ.get('ERNIE_MAX_TOKENS', 1024))
    ERNIE_TEMPERATURE = float(os.environ.get('ERNIE_TEMPERATURE', 0.7))
    ERNIE_TOP_P = float(os.environ.get('ERNIE_TOP_P', 0.9))
    ERNIE_USE_LOCAL_MODEL = os.environ.get('ERNIE_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    
    # 默认视觉语言模型（MobileNetV3轻量级图像分类模型）
    DEFAULT_VL_MODEL = os.environ.get('DEFAULT_VL_MODEL') or 'mobilenet_v3'
    
    # 语音识别配置
    SPEECH_RECOGNITION_ENABLED = os.environ.get('SPEECH_RECOGNITION_ENABLED', 'true').lower() in ['true', '1', 'yes']
    USE_FUNASR = os.environ.get('USE_FUNASR', 'false').lower() in ['true', '1', 'yes']
    WHISPER_MODEL_SIZE = os.environ.get('WHISPER_MODEL_SIZE') or 'base'
    FUNASR_MODEL_NAME = os.environ.get('FUNASR_MODEL_NAME') or 'iic/SenseVoiceSmall'
    FUNASR_MODEL_PATH = os.environ.get('FUNASR_MODEL_PATH') or './models/funasr'
    
    # 音频文件上传配置
    ALLOWED_AUDIO_EXTENSIONS = {'wav', 'mp3', 'webm', 'ogg', 'flac'}
    MAX_AUDIO_SIZE = 10 * 1024 * 1024  # 10MB
    
    # 多模型管理配置
    ENABLE_MULTI_MODEL = os.environ.get('ENABLE_MULTI_MODEL', 'true').lower() in ['true', '1', 'yes']
    AUTO_LOAD_MODELS = os.environ.get('AUTO_LOAD_MODELS', 'true').lower() in ['true', '1', 'yes']
    MODEL_LOAD_TIMEOUT = int(os.environ.get('MODEL_LOAD_TIMEOUT', 300))  # 5分钟
    
    # 日志配置
    LOG_LEVEL = os.environ.get('LOG_LEVEL') or 'INFO'
    LOG_FILE = os.environ.get('LOG_FILE') or 'logs/app.log'
    
    # API限流配置
    RATELIMIT_STORAGE_URL = os.environ.get('RATELIMIT_STORAGE_URL') or 'memory://'
    RATELIMIT_DEFAULT = "100/hour"
    
    # CORS配置
    CORS_ORIGINS = os.environ.get('CORS_ORIGINS', '*').split(',')
    
    # 分页配置
    DEFAULT_PAGE_SIZE = 10
    MAX_PAGE_SIZE = 100


class DevelopmentConfig(Config):
    """开发环境配置"""
    DEBUG = True
    
    # 开发环境MySQL配置
    MYSQL_HOST = os.environ.get('DEV_MYSQL_HOST') or 'localhost'
    MYSQL_PORT = os.environ.get('DEV_MYSQL_PORT') or '3306'
    MYSQL_USER = os.environ.get('DEV_MYSQL_USER') or 'root'
    MYSQL_PASSWORD = os.environ.get('DEV_MYSQL_PASSWORD') or 'password'
    MYSQL_DATABASE = os.environ.get('DEV_MYSQL_DATABASE') or 'agricultural_disease_qa_dev'
    
    # 开发环境下的AI服务配置（使用模拟服务）
    AI_IMAGE_RECOGNITION_URL = 'http://localhost:5001/api/v1/image-recognition'
    AI_QA_SERVICE_URL = 'http://localhost:5002/api/v1/qa'


class TestingConfig(Config):
    """测试环境配置"""
    TESTING = True
    
    # 测试环境MySQL配置
    MYSQL_HOST = os.environ.get('TEST_MYSQL_HOST') or 'localhost'
    MYSQL_PORT = os.environ.get('TEST_MYSQL_PORT') or '3306'
    MYSQL_USER = os.environ.get('TEST_MYSQL_USER') or 'root'
    MYSQL_PASSWORD = os.environ.get('TEST_MYSQL_PASSWORD') or 'password'
    MYSQL_DATABASE = os.environ.get('TEST_MYSQL_DATABASE') or 'agricultural_disease_qa_test'
    
    WTF_CSRF_ENABLED = False
    
    # 测试环境连接池配置
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        'pool_recycle': 3600,
        'pool_size': 5,
        'max_overflow': 10
    }
    
    # 禁用限流
    RATELIMIT_DEFAULT = "10000/hour"


class ProductionConfig(Config):
    """生产环境配置"""
    DEBUG = False
    
    # 生产环境应该设置强密码，这里提供默认值便于测试
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-secret-key-change-in-production'
    JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY') or 'jwt-secret-string'
    
    # 生产环境MySQL配置（提供默认值便于测试）
    MYSQL_HOST = os.environ.get('PROD_MYSQL_HOST') or 'localhost'
    MYSQL_PORT = os.environ.get('PROD_MYSQL_PORT') or '3306'
    MYSQL_USER = os.environ.get('PROD_MYSQL_USER') or 'root'
    MYSQL_PASSWORD = os.environ.get('PROD_MYSQL_PASSWORD') or 'password'
    MYSQL_DATABASE = os.environ.get('PROD_MYSQL_DATABASE') or 'agricultural_disease_qa'
    
    # 生产环境SQLAlchemy配置（优先使用SQLite便于测试）
    use_mysql = os.environ.get('USE_MYSQL', '').lower() in ['true', '1', 'yes']
    
    if use_mysql:
        try:
            import pymysql
            SQLALCHEMY_DATABASE_URI = os.environ.get('PROD_DATABASE_URL') or \
                f'mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}?charset=utf8mb4'
        except ImportError:
            SQLALCHEMY_DATABASE_URI = 'sqlite:///agricultural_disease_qa.db'
    else:
        SQLALCHEMY_DATABASE_URI = 'sqlite:///agricultural_disease_qa.db'
    
    # 生产环境Redis配置（提供默认值便于测试）
    REDIS_URL = os.environ.get('PROD_REDIS_URL') or 'redis://localhost:6379/0'
    
    # 生产环境AI服务配置
    AI_IMAGE_RECOGNITION_URL = os.environ.get('PROD_AI_IMAGE_RECOGNITION_URL')
    AI_QA_SERVICE_URL = os.environ.get('PROD_AI_QA_SERVICE_URL')
    
    LOG_LEVEL = 'WARNING'


# 配置字典
config = {
    'development': DevelopmentConfig,
    'testing': TestingConfig,
    'production': ProductionConfig,
    'default': DevelopmentConfig
}