"""
农产品病虫害智能问答系统 - 反馈API
实现识别结果反馈功能
"""

from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.response import success_response, error_response, validation_error_response

feedback_bp = Blueprint('feedback', __name__)


@feedback_bp.route('', methods=['GET'])
def feedback_info():
    """反馈API信息 - 无需认证"""
    return success_response(
        data={
            'name': '反馈管理API',
            'version': '1.0.0',
            'endpoints': {
                'submit': '/submit (POST)',
                'list': '/list (GET)',
                'stats': '/stats (GET)'
            }
        },
        message="反馈API正常"
    )


@feedback_bp.route('/submit', methods=['POST'])
@jwt_required()
def submit_feedback():
    """提交反馈"""
    return success_response(
        data={
            'feedbackId': 'sample-feedback-id',
            'submitTime': '2024-01-01T00:00:00'
        },
        message="反馈提交成功"
    )


@feedback_bp.route('/list', methods=['GET'])
@jwt_required()
def get_feedback_list():
    """获取反馈列表"""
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


@feedback_bp.route('/stats', methods=['GET'])
@jwt_required()
def get_feedback_stats():
    """获取反馈统计"""
    return success_response(
        data={
            'totalFeedbacks': 0,
            'averageRating': 0,
            'ratingDistribution': {
                '5': 0,
                '4': 0,
                '3': 0,
                '2': 0,
                '1': 0
            }
        },
        message="查询成功"
    )