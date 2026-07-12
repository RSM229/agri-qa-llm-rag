"""
农产品病虫害智能问答系统 - 数据验证工具
"""

import re
from typing import Optional


def validate_phone(phone: str) -> bool:
    """
    验证手机号格式
    
    Args:
        phone: 手机号字符串
        
    Returns:
        bool: 是否有效
    """
    if not phone:
        return False
    
    # 中国大陆手机号正则表达式
    phone_pattern = re.compile(r'^1[3-9]\d{9}$')
    return phone_pattern.match(phone) is not None


def validate_password(password: str) -> Optional[str]:
    """
    验证密码强度
    
    Args:
        password: 密码字符串
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not password:
        return "密码不能为空"
    
    if len(password) < 6:
        return "密码长度不能少于6位"
    
    if len(password) > 20:
        return "密码长度不能超过20位"
    
    # 检查密码强度（至少包含字母和数字）
    if not re.search(r'[A-Za-z]', password):
        return "密码必须包含字母"
    
    if not re.search(r'\d', password):
        return "密码必须包含数字"
    
    return None


def validate_nickname(nickname: str) -> Optional[str]:
    """
    验证昵称格式
    
    Args:
        nickname: 昵称字符串
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not nickname:
        return "昵称不能为空"
    
    if len(nickname) < 2:
        return "昵称长度不能少于2个字符"
    
    if len(nickname) > 20:
        return "昵称长度不能超过20个字符"
    
    # 检查昵称是否包含特殊字符
    if re.search(r'[<>\"\'&]', nickname):
        return "昵称不能包含特殊字符"
    
    return None


def validate_crop_type(crop_type: str) -> Optional[str]:
    """
    验证农作物类型
    
    Args:
        crop_type: 农作物类型字符串
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not crop_type:
        return "农作物类型不能为空"
    
    # 常见农作物类型
    valid_crops = [
        '水稻', '小麦', '玉米', '大豆', '棉花',
        '油菜', '花生', '芝麻', '向日葵', '甘蔗',
        '番茄', '黄瓜', '茄子', '辣椒', '白菜',
        '萝卜', '胡萝卜', '土豆', '红薯', '洋葱'
    ]
    
    if crop_type not in valid_crops:
        return f"不支持的农作物类型，支持的类型：{', '.join(valid_crops)}"
    
    return None


def validate_image_format(image_format: str) -> bool:
    """
    验证图片格式
    
    Args:
        image_format: 图片格式字符串
        
    Returns:
        bool: 是否有效
    """
    valid_formats = {'jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'}
    return image_format.lower() in valid_formats


def validate_image_size(image_size: int, max_size: int = 16 * 1024 * 1024) -> Optional[str]:
    """
    验证图片大小
    
    Args:
        image_size: 图片大小（字节）
        max_size: 最大允许大小（字节）
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if image_size <= 0:
        return "图片大小必须大于0"
    
    if image_size > max_size:
        return f"图片大小不能超过{max_size // (1024 * 1024)}MB"
    
    return None


def validate_rating(rating: int) -> Optional[str]:
    """
    验证评分
    
    Args:
        rating: 评分值
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not isinstance(rating, int):
        return "评分必须是整数"
    
    if rating < 1 or rating > 5:
        return "评分必须在1-5之间"
    
    return None


def validate_page_size(page_size: int, max_page_size: int = 100) -> Optional[str]:
    """
    验证分页大小
    
    Args:
        page_size: 分页大小
        max_page_size: 最大分页大小
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not isinstance(page_size, int):
        return "分页大小必须是整数"
    
    if page_size < 1:
        return "分页大小必须大于0"
    
    if page_size > max_page_size:
        return f"分页大小不能超过{max_page_size}"
    
    return None


def validate_page_number(page: int) -> Optional[str]:
    """
    验证页码
    
    Args:
        page: 页码
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not isinstance(page, int):
        return "页码必须是整数"
    
    if page < 1:
        return "页码必须大于0"
    
    return None


def validate_disease_name(disease_name: str) -> Optional[str]:
    """
    验证病虫害名称
    
    Args:
        disease_name: 病虫害名称
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not disease_name:
        return "病虫害名称不能为空"
    
    if len(disease_name) < 2:
        return "病虫害名称长度不能少于2个字符"
    
    if len(disease_name) > 50:
        return "病虫害名称长度不能超过50个字符"
    
    # 检查是否包含特殊字符
    if re.search(r'[<>\"\'&]', disease_name):
        return "病虫害名称不能包含特殊字符"
    
    return None


def validate_description(description: str, max_length: int = 1000) -> Optional[str]:
    """
    验证描述文本
    
    Args:
        description: 描述文本
        max_length: 最大长度
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not description:
        return "描述不能为空"
    
    if len(description) > max_length:
        return f"描述长度不能超过{max_length}个字符"
    
    return None


def validate_question(question: str, min_length: int = 5, max_length: int = 500) -> Optional[str]:
    """
    验证问题文本
    
    Args:
        question: 问题文本
        min_length: 最小长度
        max_length: 最大长度
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not question:
        return "问题不能为空"
    
    if len(question) < min_length:
        return f"问题长度不能少于{min_length}个字符"
    
    if len(question) > max_length:
        return f"问题长度不能超过{max_length}个字符"
    
    return None


def validate_answer(answer: str, min_length: int = 10, max_length: int = 2000) -> Optional[str]:
    """
    验证回答文本
    
    Args:
        answer: 回答文本
        min_length: 最小长度
        max_length: 最大长度
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not answer:
        return "回答不能为空"
    
    if len(answer) < min_length:
        return f"回答长度不能少于{min_length}个字符"
    
    if len(answer) > max_length:
        return f"回答长度不能超过{max_length}个字符"
    
    return None


def validate_role(role: str) -> Optional[str]:
    """
    验证用户角色
    
    Args:
        role: 用户角色
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    valid_roles = ['farmer', 'expert', 'admin']
    
    if role not in valid_roles:
        return f"用户角色必须是：{', '.join(valid_roles)}"
    
    return None


def validate_treatments(treatments: list) -> Optional[str]:
    """
    验证防治方法
    
    Args:
        treatments: 防治方法列表
        
    Returns:
        Optional[str]: 错误信息，如果为None则表示验证通过
    """
    if not isinstance(treatments, list):
        return "防治方法必须是数组"
    
    if len(treatments) == 0:
        return "防治方法不能为空"
    
    valid_types = ['chemical', 'biological', 'agricultural']
    
    for i, treatment in enumerate(treatments):
        if not isinstance(treatment, dict):
            return f"第{i+1}个防治方法必须是对象"
        
        if 'type' not in treatment or treatment['type'] not in valid_types:
            return f"第{i+1}个防治方法类型必须是：{', '.join(valid_types)}"
        
        if 'name' not in treatment or not treatment['name']:
            return f"第{i+1}个防治方法名称不能为空"
        
        if 'description' not in treatment or not treatment['description']:
            return f"第{i+1}个防治方法描述不能为空"
    
    return None