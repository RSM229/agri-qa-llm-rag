"""
农产品病虫害智能问答系统 - 主应用程序
基于Flask的Web应用程序入口点
"""

import os
import logging

# 先加载环境变量文件，再导入其他模块
try:
    from dotenv import load_dotenv
    
    env_files = ['.env.local', '.env']
    for env_file in env_files:
        env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), env_file)
        if os.path.exists(env_path):
            load_dotenv(env_path)
            print(f"已加载环境变量文件: {env_file}")
except ImportError:
    print("未安装python-dotenv，跳过.env文件加载")

from flask import Flask, jsonify, request, render_template
from flask_cors import CORS
from flask_jwt_extended import JWTManager
from config.config import config
from utils.database import init_db
from utils.response import standard_response

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('logs/app.log'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

def create_app(config_name=None):
    """应用程序工厂函数"""
    if config_name is None:
        config_name = os.getenv('FLASK_ENV', 'development')
    
    # 去除环境变量中的空格
    config_name = config_name.strip()
    
    app = Flask(__name__)
    app.config.from_object(config[config_name])
    
    # 初始化数据库
    from utils.database import db, init_db
    init_db(app)
    
    # 延迟加载模型，避免重复定义映射器
    def get_models():
        from utils.database import User, UserImage, RecognitionRecord, QARecord, Knowledge, Feedback
        return {
            'User': User,
            'UserImage': UserImage,
            'RecognitionRecord': RecognitionRecord,
            'QARecord': QARecord,
            'Knowledge': Knowledge,
            'Feedback': Feedback
        }
    
    with app.app_context():
        app.models = get_models()
        app.db = db
    
    # 初始化CORS - 允许外部IP访问
    CORS(app, resources={
        r"/api/*": {
            "origins": "*",  # 允许所有来源，方便外部访问
            "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization", "X-Requested-With"],
            "supports_credentials": True
        },
        r"/*": {
            "origins": "*",  # 也允许根路径访问
            "methods": ["GET", "OPTIONS"],
            "allow_headers": ["Content-Type", "Authorization", "X-Requested-With"]
        }
    })
    
    # 初始化JWT
    jwt = JWTManager(app)
    
    # 延迟导入蓝图，避免在模块级别导入模型
    from api.auth import auth_bp
    from api.user import user_bp
    from api.recognition import recognition_bp
    from api.qa import qa_bp
    from api.knowledge import knowledge_bp
    from api.history import history_bp
    from api.feedback import feedback_bp
    from api.speech import speech_bp
    
    # 注册蓝图
    app.register_blueprint(auth_bp, url_prefix='/api/v1/auth')
    app.register_blueprint(user_bp, url_prefix='/api/v1/user')
    app.register_blueprint(recognition_bp, url_prefix='/api/v1/recognition')
    app.register_blueprint(qa_bp, url_prefix='/api/v1/qa')
    app.register_blueprint(knowledge_bp, url_prefix='/api/v1/knowledge')
    app.register_blueprint(history_bp, url_prefix='/api/v1/history')
    app.register_blueprint(feedback_bp, url_prefix='/api/v1/feedback')
    app.register_blueprint(speech_bp, url_prefix='/api/v1/speech')
    
    # 初始化模型管理器（延迟导入以避免循环依赖）
    with app.app_context():
        from utils.model_manager import initialize_all_models
        initialize_all_models()
        logger.info("模型管理器初始化完成")
    
    @app.route('/')
    def root():
        """根路径接口 - 返回Web界面"""
        return render_template('index.html')
    
    @app.route('/health')
    def health_check():
        """健康检查接口"""
        return jsonify({
            "status": "healthy",
            "service": "agricultural-disease-qa",
            "version": "1.0.0"
        })
    
    @app.route('/api/v1')
    def api_info():
        """API信息接口"""
        return jsonify({
            "name": "农产品病虫害智能问答系统API",
            "version": "1.0.0",
            "endpoints": {
                "auth": "/api/v1/auth",
                "user": "/api/v1/user", 
                "recognition": "/api/v1/recognition",
                "qa": "/api/v1/qa",
                "knowledge": "/api/v1/knowledge",
                "history": "/api/v1/history",
                "feedback": "/api/v1/feedback"
            }
        })
    
    @app.errorhandler(404)
    def not_found(error):
        return standard_response(
            success=False,
            message="接口不存在",
            code=404
        ), 404
    
    @app.errorhandler(500)
    def internal_error(error):
        logger.error(f"服务器内部错误: {error}")
        return standard_response(
            success=False,
            message="服务器内部错误",
            code=500
        ), 500
    
    @app.errorhandler(400)
    def bad_request(error):
        return standard_response(
            success=False,
            message="请求参数错误",
            code=400
        ), 400
    
    return app

# 创建应用程序实例
app = create_app()

if __name__ == '__main__':
    # 确保日志目录存在
    os.makedirs('logs', exist_ok=True)
    
    # 确保上传目录存在
    os.makedirs('uploads', exist_ok=True)
    
    logger.info("启动农产品病虫害智能问答系统...")
    logger.info(f"环境: {os.getenv('FLASK_ENV', 'development')}")
    logger.info(f"调试模式: {app.debug}")
    
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=app.debug,
        threaded=True
    )