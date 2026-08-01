"""
农产品病虫害智能问答系统 - 用户认证API
实现用户注册、登录、注销等功能
"""

import re
from datetime import datetime
from flask import Blueprint, request, jsonify
from flask_jwt_extended import (
    jwt_required, create_access_token, 
    create_refresh_token, get_jwt_identity,
    get_jwt
)
from werkzeug.security import generate_password_hash, check_password_hash
from utils.database import get_user_by_phone, create_user, update_user_last_login
from flask import current_app
from utils.response import (
    success_response, error_response, 
    validation_error_response, unauthorized_response
)
from utils.validators import validate_phone, validate_password


auth_bp = Blueprint('auth', __name__)


@auth_bp.route('', methods=['GET'])
def auth_info():
    """用户认证API信息 - 无需认证"""
    return success_response(
        data={
            'name': '用户认证API',
            'version': '1.0.0',
            'endpoints': {
                'register': '/register (POST)',
                'login': '/login (POST)',
                'refresh': '/refresh (POST)',
                'logout': '/logout (POST)',
                'verify_token': '/verify-token (GET)',
                'change_password': '/change-password (POST)',
                'forgot_password': '/forgot-password (POST)'
            }
        },
        message="用户认证API正常"
    )


@auth_bp.route('/register', methods=['POST'])
def register():
    """
    用户注册
    
    Request Body:
    {
        "phone": "string, 手机号",
        "password": "string, 密码",
        "nickname": "string, 昵称(可选)",
        "role": "string, 用户角色(可选，默认farmer)"
    }
    """
    try:
        data = request.get_json()
        
        # 验证必填字段
        required_fields = ['phone', 'password']
        errors = []
        
        for field in required_fields:
            if not data.get(field):
                errors.append(f"{field}字段不能为空")
        
        if errors:
            return validation_error_response(errors)
        
        phone = data['phone'].strip()
        password = data['password']
        nickname = data.get('nickname', '').strip()
        role = data.get('role', 'farmer')
        
        # 验证手机号格式
        if not validate_phone(phone):
            errors.append("手机号格式不正确")
        
        # 验证密码强度
        password_error = validate_password(password)
        if password_error:
            errors.append(password_error)
        
        # 验证角色
        valid_roles = ['farmer', 'expert', 'admin']
        if role not in valid_roles:
            errors.append(f"用户角色必须是: {', '.join(valid_roles)}")
        
        if errors:
            return validation_error_response(errors)
        
        # 检查手机号是否已注册
        existing_user = get_user_by_phone(phone)
        if existing_user:
            return error_response(
                message="该手机号已注册",
                code=409
            )
        
        # 先设置密码哈希，再创建用户
        user_data = {
            'phone': phone,
            'nickname': nickname or f"用户{phone[-4:]}",
            'role': role,
            'password_hash': generate_password_hash(password)  # 直接在这里生成密码哈希
        }
        
        try:
            new_user = create_user(user_data)
            current_app.logger.info(f"用户创建成功，用户ID: {new_user.user_id}")
            
            # 验证用户是否正确创建
            from utils.database import db, User
            created_user = db.session.query(User).filter_by(user_id=new_user.user_id).first()
            
            if not created_user:
                current_app.logger.error(f"用户创建失败，未找到用户ID: {new_user.user_id}")
                return error_response(
                    message="用户创建失败",
                    code=500
                )
            
            # 验证密码哈希是否正确保存
            if not created_user.password_hash:
                current_app.logger.error(f"密码哈希未正确保存，用户ID: {new_user.user_id}")
                return error_response(
                    message="密码保存失败",
                    code=500
                )
            
            current_app.logger.info(f"用户注册成功，用户ID: {new_user.user_id}")
            
        except Exception as e:
            current_app.logger.error(f"用户创建异常: {str(e)}", exc_info=True)
            return error_response(
                message="用户创建失败",
                code=500
            )
        
        # 生成访问令牌
        access_token = create_access_token(identity=new_user.user_id)
        refresh_token = create_refresh_token(identity=new_user.user_id)
        
        return success_response(
            data={
                'token': access_token,
                'refreshToken': refresh_token,
                'user': new_user.to_dict()
            },
            message="注册成功"
        )
        
    except Exception as e:
        return error_response(
            message="注册失败，请稍后重试",
            code=500
        )


@auth_bp.route('/login', methods=['POST'])
def login():
    """
    用户登录
    
    Request Body:
    {
        "phone": "string, 手机号",
        "password": "string, 密码"
    }
    """
    try:
        data = request.get_json()
        current_app.logger.info(f"登录请求数据: {data}")
        
        # 验证必填字段
        required_fields = ['phone', 'password']
        errors = []
        
        for field in required_fields:
            if not data.get(field):
                errors.append(f"{field}字段不能为空")
        
        if errors:
            current_app.logger.info(f"字段验证失败: {errors}")
            return validation_error_response(errors)
        
        phone = data['phone'].strip()
        password = data['password']
        
        current_app.logger.info(f"尝试登录用户: {phone}")
        
        # 查找用户
        user = get_user_by_phone(phone)
        current_app.logger.info(f"查找用户结果: {user is not None}")
        
        if not user:
            current_app.logger.warning(f"用户不存在: {phone}")
            return unauthorized_response("手机号或密码错误")
        
        # 验证密码
        password_check_result = user.check_password(password)
        current_app.logger.info(f"密码验证结果: {password_check_result}")
        
        if not password_check_result:
            current_app.logger.warning(f"密码错误: {phone}")
            return unauthorized_response("手机号或密码错误")
        
        # 检查用户是否被禁用
        if not user.is_active:
            current_app.logger.warning(f"账户已被禁用: {phone}")
            return unauthorized_response("账户已被禁用")
        
        # 更新最后登录时间
        update_user_last_login(user.user_id)
        
        # 生成访问令牌
        access_token = create_access_token(identity=user.user_id)
        refresh_token = create_refresh_token(identity=user.user_id)
        
        current_app.logger.info(f"用户登录成功: {phone}")
        
        return success_response(
            data={
                'token': access_token,
                'refreshToken': refresh_token,
                'user': user.to_dict()
            },
            message="登录成功"
        )
        
    except Exception as e:
        current_app.logger.error(f"登录异常: {str(e)}", exc_info=True)
        return error_response(
            message="登录失败，请稍后重试",
            code=500
        )


@auth_bp.route('/refresh', methods=['POST'])
@jwt_required(refresh=True)
def refresh():
    """
    刷新访问令牌
    
    Header: Authorization: Bearer <refresh_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 查找用户
        from utils.database import db, User
        user = db.session.query(User).filter_by(user_id=current_user_id).first()
        if not user:
            return unauthorized_response("用户不存在")
        
        # 检查用户是否被禁用
        if not user.is_active:
            return unauthorized_response("账户已被禁用")
        
        # 生成新的访问令牌
        new_access_token = create_access_token(identity=current_user_id)
        new_refresh_token = create_refresh_token(identity=current_user_id)
        
        return success_response(
            data={
                'token': new_access_token,
                'refreshToken': new_refresh_token
            },
            message="令牌刷新成功"
        )
        
    except Exception as e:
        return error_response(
            message="令牌刷新失败",
            code=500
        )


@auth_bp.route('/logout', methods=['POST'])
@jwt_required()
def logout():
    """
    用户注销
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        # 在实际应用中，这里可以将令牌加入黑名单
        # 由于使用了JWT的无状态特性，这里主要记录日志
        current_user_id = get_jwt_identity()
        
        # 记录注销日志（在实际应用中可以实现令牌黑名单）
        return success_response(message="注销成功")
        
    except Exception as e:
        return error_response(
            message="注销失败",
            code=500
        )


@auth_bp.route('/change-password', methods=['POST'])
@jwt_required()
def change_password():
    """
    修改密码
    
    Header: Authorization: Bearer <access_token>
    
    Request Body:
    {
        "oldPassword": "string, 旧密码",
        "newPassword": "string, 新密码"
    }
    """
    try:
        current_user_id = get_jwt_identity()
        data = request.get_json()
        
        # 验证必填字段
        required_fields = ['oldPassword', 'newPassword']
        errors = []
        
        for field in required_fields:
            if not data.get(field):
                errors.append(f"{field}字段不能为空")
        
        if errors:
            return validation_error_response(errors)
        
        old_password = data['oldPassword']
        new_password = data['newPassword']
        
        # 验证新密码强度
        password_error = validate_password(new_password)
        if password_error:
            errors.append(password_error)
        
        if errors:
            return validation_error_response(errors)
        
        # 查找用户
        from utils.database import db, User
        user = db.session.query(User).filter_by(user_id=current_user_id).first()
        if not user:
            return unauthorized_response("用户不存在")
        
        # 验证旧密码
        if not user.check_password(old_password):
            return unauthorized_response("旧密码错误")
        
        # 更新密码
        user.set_password(new_password)
        db.session.commit()
        
        return success_response(message="密码修改成功")
        
    except Exception as e:
        return error_response(
            message="密码修改失败",
            code=500
        )


@auth_bp.route('/verify-token', methods=['GET'])
@jwt_required()
def verify_token():
    """
    验证令牌有效性
    
    Header: Authorization: Bearer <access_token>
    """
    try:
        current_user_id = get_jwt_identity()
        
        # 查找用户
        from utils.database import db, User
        user = db.session.query(User).filter_by(user_id=current_user_id).first()
        if not user:
            return unauthorized_response("用户不存在")
        
        # 检查用户是否被禁用
        if not user.is_active:
            return unauthorized_response("账户已被禁用")
        
        return success_response(
            data={'user': user.to_dict()},
            message="令牌有效"
        )
        
    except Exception as e:
        return error_response(
            message="令牌验证失败",
            code=500
        )


@auth_bp.route('/forgot-password', methods=['POST'])
def forgot_password():
    """
    忘记密码（模拟发送重置链接）
    
    Request Body:
    {
        "phone": "string, 手机号"
    }
    """
    try:
        data = request.get_json()
        
        if not data.get('phone'):
            return validation_error_response(["手机号字段不能为空"])
        
        phone = data['phone'].strip()
        
        # 验证手机号格式
        if not validate_phone(phone):
            return validation_error_response(["手机号格式不正确"])
        
        # 查找用户
        user = get_user_by_phone(phone)
        if not user:
            return error_response(
                message="该手机号未注册",
                code=404
            )
        
        # 在实际应用中，这里应该发送短信验证码或重置链接
        # 这里模拟发送成功
        return success_response(
            message="重置密码链接已发送（模拟）"
        )
        
    except Exception as e:
        return error_response(
            message="发送重置链接失败",
            code=500
        )