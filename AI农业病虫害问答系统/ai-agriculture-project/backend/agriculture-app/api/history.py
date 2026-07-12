"""
农产品病虫害智能问答系统 - 历史记录API
实现识别记录和问答记录的查询功能
"""

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.response import success_response, error_response, validation_error_response

history_bp = Blueprint('history', __name__)


@history_bp.route('', methods=['GET'])
def history_info():
    """历史记录API信息 - 无需认证"""
    return success_response(
        data={
            'name': '历史记录API',
            'version': '1.0.0',
            'endpoints': {
                'recognition_history': '/recognition (GET)',
                'qa_history': '/qa (GET)',
                'delete_recognition': '/recognition/{id} (DELETE)',
                'delete_qa': '/qa/{id} (DELETE)'
            }
        },
        message="历史记录API正常"
    )


@history_bp.route('/recognition', methods=['GET'])
@jwt_required()
def get_recognition_history():
    """获取识别历史记录"""
    return success_response(
        data={
            'list': [],
            'pagination': {
                'page': 1,
                'pageSize': 10,
                'total': 0,
                'totalPages': 0,
                'hasNext': False,
                'hasPrev': False
            }
        },
        message="查询成功"
    )


@history_bp.route('/qa', methods=['GET'])
@jwt_required()
def get_qa_history():
    """获取问答历史记录"""
    return success_response(
        data={
            'list': [],
            'pagination': {
                'page': 1,
                'pageSize': 10,
                'total': 0,
                'totalPages': 0,
                'hasNext': False,
                'hasPrev': False
            }
        },
        message="查询成功"
    )


@history_bp.route('/recognition/<record_id>', methods=['DELETE'])
@jwt_required()
def delete_recognition_record(record_id):
    """删除识别记录"""
    return success_response(message="删除成功")


@history_bp.route('/qa/<qa_id>', methods=['DELETE'])
@jwt_required()
def delete_qa_record(qa_id):
    """删除问答记录"""
    return success_response(message="删除成功")