"""
农产品病虫害智能问答系统 - 知识库管理API
实现病虫害知识的增删改查操作
"""

import uuid
from datetime import datetime
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
from utils.response import success_response, error_response, validation_error_response
from utils.database import (
    get_all_knowledge, get_knowledge_by_id, create_knowledge,
    update_knowledge, delete_knowledge, search_knowledge,
    get_knowledge_categories, get_knowledge_statistics, Knowledge, db
)

knowledge_bp = Blueprint('knowledge', __name__)


@knowledge_bp.route('', methods=['GET'])
def knowledge_info():
    """知识库API信息 - 无需认证"""
    return success_response(
        data={
            'name': '知识库管理API',
            'version': '1.0.0',
            'endpoints': {
                'diseases': '/diseases',
                'diseases_list': '/diseases (GET)',
                'add_disease': '/diseases (POST)',
                'update_disease': '/diseases/{id} (PUT)',
                'delete_disease': '/diseases/{id} (DELETE)',
                'search': '/search (POST)',
                'categories': '/categories (GET)',
                'statistics': '/statistics (GET)'
            }
        },
        message="知识库API正常"
    )


@knowledge_bp.route('/diseases', methods=['GET'])
@jwt_required()
def get_diseases():
    """获取病虫害知识列表"""
    try:
        # 获取请求参数
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('pageSize', 10))
        category = request.args.get('category')
        severity = request.args.get('severity')
        search = request.args.get('search')
        
        # 使用搜索函数
        knowledge_list, total = search_knowledge(
            keyword=search or '',
            category=category,
            severity=severity,
            page=page,
            page_size=page_size
        )
        
        # 转换为前端需要的格式
        diseases_list = []
        for knowledge in knowledge_list:
            diseases_list.append(knowledge.to_dict())
        
        # 计算分页信息
        total_pages = (total + page_size - 1) // page_size
        has_next = page < total_pages
        has_prev = page > 1
        
        return success_response(
            data={
                'list': diseases_list,
                'pagination': {
                    'page': page,
                    'pageSize': page_size,
                    'total': total,
                    'totalPages': total_pages,
                    'hasNext': has_next,
                    'hasPrev': has_prev
                }
            },
            message="查询成功"
        )
    except Exception as e:
        return error_response(message=f"获取知识库数据失败: {str(e)}")


@knowledge_bp.route('/diseases', methods=['POST'])
@jwt_required()
def add_disease():
    """添加病虫害知识"""
    try:
        data = request.get_json()
        if not data:
            return validation_error_response(message="请求数据不能为空")
        
        # 验证必填字段
        required_fields = ['diseaseName', 'description', 'treatments', 'category', 'severity']
        for field in required_fields:
            if field not in data or not data[field]:
                return validation_error_response(message=f"{field}不能为空")
        
        # 创建知识库记录
        knowledge_data = {
            'disease_name': data['diseaseName'],
            'description': data['description'],
            'treatments': data['treatments'],
            'images': data.get('images', []),
            'category': data['category'],
            'severity': data['severity'],
            'version': data.get('version', '1.0'),
            'is_active': True,
            'create_time': datetime.now(),
            'update_time': datetime.now()
        }
        
        # 使用创建函数
        knowledge = create_knowledge(knowledge_data)
        
        return success_response(
            data={
                'diseaseId': knowledge.knowledge_id,
                'version': knowledge.version
            },
            message="添加成功"
        )
    except Exception as e:
        db.session.rollback()
        return error_response(message=f"添加知识库数据失败: {str(e)}")


@knowledge_bp.route('/diseases/<disease_id>', methods=['PUT'])
@jwt_required()
def update_disease(disease_id):
    """更新病虫害知识"""
    try:
        data = request.get_json()
        if not data:
            return validation_error_response(message="请求数据不能为空")
        
        # 构建更新数据
        update_data = {}
        if 'diseaseName' in data:
            update_data['disease_name'] = data['diseaseName']
        if 'description' in data:
            update_data['description'] = data['description']
        if 'treatments' in data:
            update_data['treatments'] = data['treatments']
        if 'images' in data:
            update_data['images'] = data['images']
        if 'category' in data:
            update_data['category'] = data['category']
        if 'severity' in data:
            update_data['severity'] = data['severity']
        if 'version' in data:
            update_data['version'] = data['version']
        
        # 使用更新函数
        knowledge = update_knowledge(disease_id, update_data)
        if not knowledge:
            return error_response(message="知识库记录不存在")
        
        return success_response(
            data={
                'diseaseId': knowledge.knowledge_id,
                'version': knowledge.version
            },
            message="更新成功"
        )
    except Exception as e:
        db.session.rollback()
        return error_response(message=f"更新知识库数据失败: {str(e)}")


@knowledge_bp.route('/diseases/<disease_id>', methods=['DELETE'])
@jwt_required()
def delete_disease(disease_id):
    """删除病虫害知识"""
    try:
        # 使用删除函数
        success = delete_knowledge(disease_id)
        if not success:
            return error_response(message="知识库记录不存在")
        
        return success_response(message="删除成功")
    except Exception as e:
        db.session.rollback()
        return error_response(message=f"删除知识库数据失败: {str(e)}")


@knowledge_bp.route('/diseases/<disease_id>/public', methods=['GET'])
def get_disease_by_id_public(disease_id):
    """根据ID获取病虫害知识详情 - 公开接口，无需认证"""
    try:
        knowledge = get_knowledge_by_id(disease_id)
        if not knowledge:
            return error_response(message="知识库记录不存在")
        
        if not knowledge.is_active:
            return error_response(message="知识库记录已删除")
        
        # 返回公开版本的数据（可能隐藏一些敏感信息）
        public_data = knowledge.to_dict()
        return success_response(
            data=public_data,
            message="查询成功"
        )
    except Exception as e:
        return error_response(message=f"获取知识库详情失败: {str(e)}")


@knowledge_bp.route('/diseases/<disease_id>', methods=['GET'])
@jwt_required()
def get_disease_by_id(disease_id):
    """根据ID获取病虫害知识详情"""
    try:
        knowledge = get_knowledge_by_id(disease_id)
        if not knowledge:
            return error_response(message="知识库记录不存在")
        
        if not knowledge.is_active:
            return error_response(message="知识库记录已删除")
        
        return success_response(
            data=knowledge.to_dict(),
            message="查询成功"
        )
    except Exception as e:
        return error_response(message=f"获取知识库详情失败: {str(e)}")


@knowledge_bp.route('/search', methods=['POST'])
@jwt_required()
def search_diseases():
    """搜索病虫害知识"""
    try:
        data = request.get_json()
        if not data:
            return validation_error_response(message="请求数据不能为空")
        
        keyword = data.get('keyword', '')
        category = data.get('category')
        severity = data.get('severity')
        page = int(data.get('page', 1))
        page_size = int(data.get('pageSize', 10))
        
        # 使用搜索函数
        knowledge_list, total = search_knowledge(
            keyword=keyword,
            category=category,
            severity=severity,
            page=page,
            page_size=page_size
        )
        
        # 转换为前端需要的格式
        diseases_list = []
        for knowledge in knowledge_list:
            diseases_list.append(knowledge.to_dict())
        
        # 计算分页信息
        total_pages = (total + page_size - 1) // page_size
        has_next = page < total_pages
        has_prev = page > 1
        
        return success_response(
            data={
                'list': diseases_list,
                'pagination': {
                    'page': page,
                    'pageSize': page_size,
                    'total': total,
                    'totalPages': total_pages,
                    'hasNext': has_next,
                    'hasPrev': has_prev
                }
            },
            message="搜索成功"
        )
    except Exception as e:
        return error_response(message=f"搜索知识库数据失败: {str(e)}")


@knowledge_bp.route('/categories', methods=['GET'])
@jwt_required()
def get_categories():
    """获取知识库分类统计"""
    try:
        # 查询所有分类
        categories = db.session.query(Knowledge.category).filter(Knowledge.is_active == True).distinct().all()
        
        # 统计每个分类的数量
        category_stats = []
        for category in categories:
            count = db.session.query(Knowledge).filter(
                Knowledge.category == category[0],
                Knowledge.is_active == True
            ).count()
            category_stats.append({
                'category': category[0],
                'count': count
            })
        
        return success_response(
            data={
                'categories': category_stats
            },
            message="查询成功"
        )
    except Exception as e:
        return error_response(message=f"获取知识库分类失败: {str(e)}")


@knowledge_bp.route('/statistics', methods=['GET'])
@jwt_required()
def get_statistics():
    """获取知识库统计信息"""
    try:
        # 使用统计函数
        statistics_data = get_knowledge_statistics()
        total_count = statistics_data['totalCount']
        category_stats = statistics_data['categoryStats']
        severity_stats = statistics_data['severityStats']
        
        # 最近添加
        recent_knowledge = db.session.query(Knowledge).filter(
            Knowledge.is_active == True
        ).order_by(Knowledge.create_time.desc()).limit(5).all()
        
        recent_list = [knowledge.to_dict() for knowledge in recent_knowledge]
        
        return success_response(
            data={
                'totalCount': total_count,
                'categoryStats': category_stats,
                'severityStats': severity_stats,
                'recentKnowledge': recent_list
            },
            message="查询成功"
        )
    except Exception as e:
        return error_response(message=f"获取知识库统计信息失败: {str(e)}")