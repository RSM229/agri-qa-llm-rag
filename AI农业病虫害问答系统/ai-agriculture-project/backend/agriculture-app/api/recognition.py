"""
农产品病虫害智能问答系统 - 图像识别API
实现图片上传、预处理、AI识别等功能
集成Qwen-2.5-VL模型进行图像识别
"""

import os
import logging
import uuid
from datetime import datetime
from flask import Blueprint, request, jsonify, current_app
from flask_jwt_extended import jwt_required, get_jwt_identity
from werkzeug.utils import secure_filename
from utils.response import success_response, error_response, validation_error_response
from utils.qwen_model import recognize_image, get_qwen_model
from utils.model_manager import get_model_manager, recognize_image_with_model

logger = logging.getLogger(__name__)

recognition_bp = Blueprint('recognition', __name__)


def allowed_file(filename):
    """检查文件类型是否合法"""
    ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'gif', 'bmp'}
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_file(file):
    """保存上传的文件"""
    try:
        # 确保上传目录存在
        upload_folder = current_app.config.get('UPLOAD_FOLDER', 'uploads')
        os.makedirs(upload_folder, exist_ok=True)
        
        # 生成安全的文件名
        filename = secure_filename(file.filename)
        file_extension = filename.rsplit('.', 1)[1].lower()
        unique_filename = f"{uuid.uuid4()}.{file_extension}"
        
        # 保存文件
        filepath = os.path.join(upload_folder, unique_filename)
        file.save(filepath)
        
        return filepath, unique_filename
        
    except Exception as e:
        logger.error(f"文件保存失败: {e}")
        raise


@recognition_bp.route('', methods=['GET'])
def recognition_info():
    """图像识别API信息 - 无需认证"""
    try:
        # 获取模型信息
        model_info = {}
        available_models = []
        
        try:
            # 尝试获取模型管理器信息
            manager = get_model_manager()
            available_models = manager.get_available_models()
            
            # 获取默认模型信息
            default_model = manager.get_model()
            if default_model:
                model_info = default_model.get_model_info()
        except Exception as e:
            logger.warning(f"无法获取模型管理器信息: {e}")
            # 回退到原有方式
            try:
                qwen_model = get_qwen_model()
                model_info = qwen_model.get_model_info()
            except Exception as e2:
                logger.warning(f"无法获取模型信息: {e2}")
                model_info = {'status': '未初始化', 'error': str(e2)}
        
        return success_response(
            data={
                'name': '多模型图像识别API',
                'version': '3.0.0',
                'default_model': current_app.config.get('DEFAULT_VL_MODEL', 'qwen_vl'),
                'model_info': model_info,
                'available_models': available_models,
                'endpoints': {
                    'identify': '/identify (POST)',
                    'upload': '/upload (POST)',
                    'models': '/models (GET)',
                    'compare': '/compare (POST)'
                }
            },
            message="图像识别API正常"
        )
        
    except Exception as e:
        logger.error(f"获取API信息失败: {e}")
        return error_response(message=f"获取API信息失败: {str(e)}")


@recognition_bp.route('/models', methods=['GET'])
def get_available_models():
    """获取所有可用模型信息 - 无需认证"""
    try:
        manager = get_model_manager()
        available_models = manager.get_available_models()
        
        # 添加模型描述信息
        model_descriptions = {
            'qwen_vl': 'Qwen2.5-VL - 阿里通义千问视觉语言模型',
            'qwen3_vl': 'Qwen3-VL - 阿里通义千问3代视觉语言模型',
            'deepseek_vl': 'Deepseek-VL - DeepSeek视觉语言模型',
            'ernie_vl': 'ERNIE-VL - 百度文心视觉语言模型'
        }
        
        for model_info in available_models:
            model_type = model_info['type']
            if model_type in model_descriptions:
                model_info['description'] = model_descriptions[model_type]
        
        return success_response(
            data={
                'models': available_models,
                'default_model': manager.default_model.value if manager.default_model else 'qwen_vl',
                'total_models': len(available_models),
                'initialized_models': len([m for m in available_models if m['info'].get('initialized')])
            },
            message="模型列表获取成功"
        )
        
    except Exception as e:
        logger.error(f"获取模型列表失败: {e}")
        return error_response(message=f"获取模型列表失败: {str(e)}")


@recognition_bp.route('/compare', methods=['POST'])
@jwt_required()
def compare_models():
    """多模型对比识别"""
    try:
        # 检查是否有文件上传
        if 'image' not in request.files:
            return validation_error_response(message="请上传图片文件")
        
        file = request.files['image']
        if file.filename == '':
            return validation_error_response(message="未选择文件")
        
        if not allowed_file(file.filename):
            return validation_error_response(message="不支持的文件格式，请上传jpg、jpeg、png、gif或bmp格式的图片")
        
        # 获取任务类型参数
        task_type = request.form.get('task_type', 'disease')
        if task_type not in ['disease', 'crop', 'general']:
            return validation_error_response(message="不支持的任务类型")
        
        # 获取要对比的模型列表
        models_to_compare = request.form.getlist('models')
        if not models_to_compare:
            # 如果没有指定模型，使用所有已初始化的模型
            manager = get_model_manager()
            available_models = manager.get_available_models()
            models_to_compare = [m['type'] for m in available_models if m['info'].get('initialized')]
        
        if len(models_to_compare) < 2:
            return validation_error_response(message="至少需要2个模型进行对比")
        
        # 保存文件
        try:
            filepath, filename = save_uploaded_file(file)
            logger.info(f"文件保存成功: {filepath}")
        except Exception as e:
            return error_response(message=f"文件保存失败: {str(e)}")
        
        # 读取图片数据
        with open(filepath, 'rb') as f:
            image_data = f.read()
        
        # 使用多个模型进行识别
        manager = get_model_manager()
        comparison_results = []
        
        for model_type in models_to_compare:
            try:
                start_time = time.time()
                result = recognize_image_with_model(
                    image=image_data,
                    model_type=model_type,
                    task_type=task_type
                )
                end_time = time.time()
                
                comparison_result = {
                    'model_type': model_type,
                    'model_name': result.get('model', model_type),
                    'response_time': end_time - start_time,
                    'success': result.get('success', False)
                }
                
                if result.get('success'):
                    comparison_result.update({
                        'disease_name': result.get('disease_name', ''),
                        'confidence': result.get('confidence', 0.0),
                        'features': result.get('features', ''),
                        'severity': result.get('severity', ''),
                        'suggestions': result.get('suggestions', ''),
                        'crop_name': result.get('crop_name', ''),
                        'growth_stage': result.get('growth_stage', ''),
                        'management_advice': result.get('management_advice', '')
                    })
                else:
                    comparison_result['error'] = result.get('error', 'Unknown error')
                
                comparison_results.append(comparison_result)
                
            except Exception as e:
                logger.error(f"模型 {model_type} 对比识别失败: {e}")
                comparison_results.append({
                    'model_type': model_type,
                    'model_name': model_type,
                    'success': False,
                    'error': str(e),
                    'response_time': 0
                })
        
        # 统计结果
        success_count = sum(1 for r in comparison_results if r['success'])
        
        return success_response(
            data={
                'imageId': filename,
                'imageUrl': f"/uploads/{filename}",
                'uploadTime': datetime.now().isoformat(),
                'taskType': task_type,
                'models_compared': models_to_compare,
                'total_models': len(models_to_compare),
                'successful_models': success_count,
                'comparison_results': comparison_results
            },
            message=f"模型对比完成，成功: {success_count}/{len(models_to_compare)}"
        )
        
    except Exception as e:
        logger.error(f"模型对比失败: {e}")
        return error_response(message=f"服务器内部错误: {str(e)}")


@recognition_bp.route('/identify', methods=['POST'])
@jwt_required(optional=True)
def identify_disease():
    """病虫害识别接口（支持游客模式）"""
    try:
        # 检查是否有文件上传
        if 'image' not in request.files:
            return validation_error_response(message="请上传图片文件")
        
        file = request.files['image']
        if file.filename == '':
            return validation_error_response(message="未选择文件")
        
        if not allowed_file(file.filename):
            return validation_error_response(message="不支持的文件格式，请上传jpg、jpeg、png、gif或bmp格式的图片")
        
        # 获取任务类型参数
        task_type = request.form.get('task_type', 'disease')
        if task_type not in ['disease', 'crop', 'general']:
            return validation_error_response(message="不支持的任务类型")
        
        # 保存文件
        try:
            filepath, filename = save_uploaded_file(file)
            logger.info(f"文件保存成功: {filepath}")
        except Exception as e:
            return error_response(message=f"文件保存失败: {str(e)}")
        
        # 获取模型类型参数
        # 优先从环境变量获取，然后从配置获取，最后使用默认值
        default_model = os.getenv('DEFAULT_VL_MODEL', current_app.config.get('DEFAULT_VL_MODEL', 'mobilenet_v3'))
        logger.info(f"DEBUG - DEFAULT_VL_MODEL: {default_model}")
        
        model_type = request.form.get('model_type', default_model)
        
        # 调用指定模型进行识别
        try:
            logger.info(f"开始使用 {model_type} 模型识别图片: {filename}")
            
            # 读取图片数据进行识别
            with open(filepath, 'rb') as f:
                image_data = f.read()
            
            # 使用多模型管理器调用模型（统一入口）
            result = recognize_image_with_model(
                image=image_data,
                model_type=model_type,
                task_type=task_type
            )
            
            # 检查识别结果
            if result.get('success', False):
                # 构建响应数据
                response_data = {
                    'imageId': filename,
                    'imageUrl': f"/uploads/{filename}",
                    'uploadTime': datetime.now().isoformat(),
                    'taskType': task_type,
                    'modelType': model_type,
                    'model': result.get('model', model_type),
                    'recognitionResult': {
                        'diseaseName': result.get('disease_name', ''),
                        'confidence': result.get('confidence', 0.0),
                        'features': result.get('features', ''),
                        'severity': result.get('severity', ''),
                        'suggestions': result.get('suggestions', '').split('\n') if result.get('suggestions') else [],
                        'cropName': result.get('crop_name', ''),
                        'growthStage': result.get('growth_stage', ''),
                        'managementAdvice': result.get('management_advice', '')
                    },
                    'rawResponse': result.get('raw_response', ''),
                    'performanceMetrics': result.get('performance_metrics', {})
                }
                
                logger.info(f"图像识别成功: {result.get('disease_name', 'N/A')} (模型: {model_type})")
                return success_response(
                    data=response_data,
                    message="识别成功"
                )
            else:
                error_msg = result.get('error', '未知错误')
                logger.error(f"图像识别失败: {error_msg} (模型: {model_type})")
                return error_response(message=f"图像识别失败: {error_msg}")
                
        except Exception as e:
            logger.error(f"模型调用失败: {e} (模型: {model_type})")
            return error_response(message=f"模型调用失败: {str(e)}")
        
    except Exception as e:
        logger.error(f"病虫害识别接口处理失败: {e}")
        return error_response(message=f"服务器内部错误: {str(e)}")


@recognition_bp.route('/upload', methods=['POST'])
@jwt_required()
def upload_image():
    """图片上传接口"""
    try:
        # 检查是否有文件上传
        if 'image' not in request.files:
            return validation_error_response(message="请上传图片文件")
        
        file = request.files['image']
        if file.filename == '':
            return validation_error_response(message="未选择文件")
        
        if not allowed_file(file.filename):
            return validation_error_response(message="不支持的文件格式，请上传jpg、jpeg、png、gif或bmp格式的图片")
        
        # 保存文件
        try:
            filepath, filename = save_uploaded_file(file)
            logger.info(f"文件上传成功: {filepath}")
            
            return success_response(
                data={
                    'imageId': filename,
                    'imageUrl': f"/uploads/{filename}",
                    'uploadTime': datetime.now().isoformat(),
                    'fileSize': os.path.getsize(filepath),
                    'fileType': file.filename.rsplit('.', 1)[1].lower()
                },
                message="上传成功"
            )
            
        except Exception as e:
            logger.error(f"文件上传失败: {e}")
            return error_response(message=f"文件上传失败: {str(e)}")
        
    except Exception as e:
        logger.error(f"图片上传接口处理失败: {e}")
        return error_response(message=f"服务器内部错误: {str(e)}")


@recognition_bp.route('/batch-identify', methods=['POST'])
@jwt_required()
def batch_identify():
    """批量图像识别接口"""
    try:
        # 检查是否有文件上传
        if 'images' not in request.files:
            return validation_error_response(message="请上传图片文件")
        
        files = request.files.getlist('images')
        if not files or all(file.filename == '' for file in files):
            return validation_error_response(message="未选择文件")
        
        # 获取任务类型参数
        task_type = request.form.get('task_type', 'disease')
        if task_type not in ['disease', 'crop', 'general']:
            return validation_error_response(message="不支持的任务类型")
        
        # 获取模型类型参数
        model_type = request.form.get('model_type', current_app.config.get('DEFAULT_VL_MODEL', 'qwen_vl'))
        
        # 处理每个文件
        results = []
        for i, file in enumerate(files):
            if file.filename == '' or not allowed_file(file.filename):
                results.append({
                    'index': i,
                    'filename': file.filename,
                    'success': False,
                    'error': '无效的文件'
                })
                continue
            
            try:
                # 保存文件
                filepath, filename = save_uploaded_file(file)
                
                # 读取图片数据进行识别
                with open(filepath, 'rb') as f:
                    image_data = f.read()
                
                # 调用模型识别（统一入口）
                result = recognize_image_with_model(
                    image=image_data,
                    model_type=model_type,
                    task_type=task_type
                )
                
                # 添加结果
                results.append({
                    'index': i,
                    'filename': filename,
                    'success': result.get('success', False),
                    'data': result if result.get('success', False) else None,
                    'error': result.get('error') if not result.get('success', False) else None
                })
                
            except Exception as e:
                results.append({
                    'index': i,
                    'filename': file.filename,
                    'success': False,
                    'error': str(e)
                })
        
        # 统计结果
        success_count = sum(1 for r in results if r['success'])
        total_count = len(results)
        
        return success_response(
            data={
                'total': total_count,
                'success': success_count,
                'failed': total_count - success_count,
                'results': results,
                'taskType': task_type
            },
            message=f"批量识别完成，成功: {success_count}/{total_count}"
        )
        
    except Exception as e:
        logger.error(f"批量图像识别接口处理失败: {e}")
        return error_response(message=f"服务器内部错误: {str(e)}")