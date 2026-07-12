"""
农产品病虫害智能问答系统 - 用户管理API
实现用户信息的增删改查操作
"""

from datetime import datetime
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity, get_jwt
from utils.database import db
from flask import current_app
from utils.response import (
    success_response, error_response, 
    validation_error_response, unauthorized_response,
    forbidden_response, paginated_response
)
from utils.validators import validate_nickname, validate_role


user_bp = Blueprint('user', __name__)


@user_bp.route('', methods=['GET'])
def user_info():
    """用户管理API信息 - 无需认证"""
    return success_response(
        data={
            'name': '用户管理API',
            'version': '1.0.0',
            'endpoints': {
                'profile': '/profile (GET, PUT)',
                'list': '/list (GET)',
                'user_by_id': '/{id} (GET, PUT, DELETE)',
                'stats': '/stats (GET)',
                'activate': '/activate/{id} (POST)',
                'deactivate': '/deactivate/{id} (POST)'
            }
        },
        message="用户管理API正常"
    )


@user_bp.route('/profile', methods=['GET'])
@jwt_required()
def get_profile():
    """
    获取用户个人信息
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 查找用户
        from utils.database import User
        user = db.session.query(User).filter_by(user_id=current_user_id).first()
        if not user:
            return unauthorized_response("用户不存在")
        
        return success_response(
            data=user.to_dict(),
            message="获取用户信息成功"
        )
        
    except Exception as e:
        return error_response(
            message="获取用户信息失败",
            code=500
        )


@user_bp.route('/profile', methods=['PUT'])
@jwt_required()
def update_profile():
    """
    更新用户个人信息
    
    Header: Authorization: Bearer <access_token>
    
    Request Body:
    {
        "nickname": "string, 昵称(可选)",
        "avatarUrl": "string, 头像URL(可选)"
    }
    """
    try:
        current_user_id = get_jwt_identity()
        data = request.get_json()
        
        # 查找用户
        from utils.database import User
        user = db.session.query(User).filter_by(user_id=current_user_id).first()
        if not user:
            return unauthorized_response("用户不存在")
        
        errors = []
        
        # 验证昵称
        if 'nickname' in data:
            nickname_error = validate_nickname(data['nickname'])
            if nickname_error:
                errors.append(nickname_error)
            else:
                user.nickname = data['nickname']
        
        # 验证头像URL
        if 'avatarUrl' in data:
            avatar_url = data['avatarUrl']
            if avatar_url and len(avatar_url) > 255:
                errors.append("头像URL长度不能超过255个字符")
            else:
                user.avatar_url = avatar_url
        
        if errors:
            return validation_error_response(errors)
        
        user.update_time = datetime.now()
        db.session.commit()
        
        return success_response(
            data=user.to_dict(),
            message="用户信息更新成功"
        )
        
    except Exception as e:
        db.session.rollback()
        return error_response(
            message="用户信息更新失败",
            code=500
        )


@user_bp.route('/list', methods=['GET'])
@jwt_required()
def get_user_list():
    """
    获取用户列表（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    
    Query Parameters:
    - page: 页码 (默认1)
    - pageSize: 每页大小 (默认10)
    - role: 用户角色过滤 (可选)
    - phone: 手机号搜索 (可选)
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 获取查询参数
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('pageSize', 10))
        role = request.args.get('role')
        phone = request.args.get('phone')
        
        # 构建查询
        query = User.query
        
        # 添加过滤条件
        if role:
            query = query.filter(User.role == role)
        
        if phone:
            query = query.filter(User.phone.contains(phone))
        
        # 按创建时间倒序排列
        query = query.order_by(User.create_time.desc())
        
        # 计算分页
        total = query.count()
        offset = (page - 1) * page_size
        users = query.offset(offset).limit(page_size).all()
        
        # 转换为字典
        user_list = [user.to_dict() for user in users]
        
        return paginated_response(
            data=user_list,
            page=page,
            page_size=page_size,
            total=total,
            message="获取用户列表成功"
        )
        
    except Exception as e:
        return error_response(
            message="获取用户列表失败",
            code=500
        )


@user_bp.route('/<user_id>', methods=['GET'])
@jwt_required()
def get_user_by_id(user_id):
    """
    根据ID获取用户信息（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 查找目标用户
        user = User.query.filter_by(user_id=user_id).first()
        if not user:
            return error_response(
                message="用户不存在",
                code=404
            )
        
        return success_response(
            data=user.to_dict(),
            message="获取用户信息成功"
        )
        
    except Exception as e:
        return error_response(
            message="获取用户信息失败",
            code=500
        )


@user_bp.route('/<user_id>', methods=['PUT'])
@jwt_required()
def update_user(user_id):
    """
    更新用户信息（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    
    Request Body:
    {
        "role": "string, 用户角色(可选)",
        "isActive": "boolean, 是否激活(可选)"
    }
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 查找目标用户
        user = User.query.filter_by(user_id=user_id).first()
        if not user:
            return error_response(
                message="用户不存在",
                code=404
            )
        
        data = request.get_json()
        errors = []
        
        # 验证角色
        if 'role' in data:
            role_error = validate_role(data['role'])
            if role_error:
                errors.append(role_error)
            else:
                user.role = data['role']
        
        # 验证激活状态
        if 'isActive' in data:
            is_active = data['isActive']
            if not isinstance(is_active, bool):
                errors.append("isActive必须是布尔值")
            else:
                user.is_active = is_active
        
        if errors:
            return validation_error_response(errors)
        
        user.update_time = datetime.now()
        db.session.commit()
        
        return success_response(
            data=user.to_dict(),
            message="用户信息更新成功"
        )
        
    except Exception as e:
        db.session.rollback()
        return error_response(
            message="用户信息更新失败",
            code=500
        )


@user_bp.route('/<user_id>', methods=['DELETE'])
@jwt_required()
def delete_user(user_id):
    """
    删除用户（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 不能删除自己
        if current_user_id == user_id:
            return error_response(
                message="不能删除自己的账户",
                code=400
            )
        
        # 查找目标用户
        user = User.query.filter_by(user_id=user_id).first()
        if not user:
            return error_response(
                message="用户不存在",
                code=404
            )
        
        # 软删除：将用户标记为不活跃
        user.is_active = False
        user.update_time = datetime.now()
        db.session.commit()
        
        return success_response(message="用户删除成功")
        
    except Exception as e:
        db.session.rollback()
        return error_response(
            message="用户删除失败",
            code=500
        )


@user_bp.route('/stats', methods=['GET'])
@jwt_required()
def get_user_stats():
    """
    获取用户统计信息（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 统计各角色用户数量
        farmer_count = User.query.filter_by(role='farmer', is_active=True).count()
        expert_count = User.query.filter_by(role='expert', is_active=True).count()
        admin_count = User.query.filter_by(role='admin', is_active=True).count()
        inactive_count = User.query.filter_by(is_active=False).count()
        
        # 统计最近7天注册用户数量
        from datetime import datetime, timedelta
        week_ago = datetime.now() - timedelta(days=7)
        recent_users = User.query.filter(
            User.create_time >= week_ago,
            User.is_active == True
        ).count()
        
        stats = {
            'totalUsers': farmer_count + expert_count + admin_count,
            'farmerCount': farmer_count,
            'expertCount': expert_count,
            'adminCount': admin_count,
            'inactiveCount': inactive_count,
            'recentUsers': recent_users
        }
        
        return success_response(
            data=stats,
            message="获取用户统计信息成功"
        )
        
    except Exception as e:
        return error_response(
            message="获取用户统计信息失败",
            code=500
        )


@user_bp.route('/activate/<user_id>', methods=['POST'])
@jwt_required()
def activate_user(user_id):
    """
    激活用户（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 查找目标用户
        user = User.query.filter_by(user_id=user_id).first()
        if not user:
            return error_response(
                message="用户不存在",
                code=404
            )
        
        # 如果用户已经是激活状态
        if user.is_active:
            return error_response(
                message="用户已经是激活状态",
                code=400
            )
        
        # 激活用户
        user.is_active = True
        user.update_time = datetime.now()
        db.session.commit()
        
        return success_response(
            data=user.to_dict(),
            message="用户激活成功"
        )
        
    except Exception as e:
        db.session.rollback()
        return error_response(
            message="用户激活失败",
            code=500
        )


@user_bp.route('/deactivate/<user_id>', methods=['POST'])
@jwt_required()
def deactivate_user(user_id):
    """
    停用用户（仅管理员）
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 验证管理员权限
        User = current_app.models['User']
        current_user = User.query.filter_by(user_id=current_user_id).first()
        if not current_user or current_user.role != 'admin':
            return forbidden_response("权限不足")
        
        # 不能停用自己
        if current_user_id == user_id:
            return error_response(
                message="不能停用自己的账户",
                code=400
            )
        
        # 查找目标用户
        user = User.query.filter_by(user_id=user_id).first()
        if not user:
            return error_response(
                message="用户不存在",
                code=404
            )
        
        # 如果用户已经是停用状态
        if not user.is_active:
            return error_response(
                message="用户已经是停用状态",
                code=400
            )
        
        # 停用用户
        user.is_active = False
        user.update_time = datetime.now()
        db.session.commit()
        
        return success_response(
            data=user.to_dict(),
            message="用户停用成功"
        )
        
    except Exception as e:
        db.session.rollback()
        return error_response(
            message="用户停用失败",
            code=500
        )