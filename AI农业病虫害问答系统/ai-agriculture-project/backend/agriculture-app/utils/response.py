"""
农产品病虫害智能问答系统 - 响应格式化工具
统一的API响应格式处理
"""

from flask import jsonify
from typing import Any, Dict, Optional


def standard_response(
    success: bool = True,
    data: Any = None,
    message: str = "操作成功",
    code: int = 200,
    errors: Optional[list] = None
) -> Dict[str, Any]:
    """
    标准化响应格式
    
    Args:
        success: 操作是否成功
        data: 返回的数据
        message: 响应消息
        code: 状态码
        errors: 错误信息列表
    
    Returns:
        Dict: 格式化的响应字典
    """
    response = {
        'code': code,
        'success': success,
        'message': message,
        'data': data
    }
    
    if errors:
        response['errors'] = errors
    
    return response


def success_response(
    data: Any = None,
    message: str = "操作成功",
    code: int = 200
) -> Dict[str, Any]:
    """
    成功响应
    
    Args:
        data: 返回的数据
        message: 成功消息
        code: 状态码
    
    Returns:
        Dict: 成功响应字典
    """
    return standard_response(
        success=True,
        data=data,
        message=message,
        code=code
    )


def error_response(
    message: str = "操作失败",
    code: int = 400,
    errors: Optional[list] = None,
    data: Any = None
) -> Dict[str, Any]:
    """
    错误响应
    
    Args:
        message: 错误消息
        code: 错误状态码
        errors: 错误详情列表
        data: 错误相关数据
    
    Returns:
        Dict: 错误响应字典
    """
    return standard_response(
        success=False,
        data=data,
        message=message,
        code=code,
        errors=errors
    )


def paginated_response(
    data: list,
    page: int,
    page_size: int,
    total: int,
    message: str = "查询成功"
) -> Dict[str, Any]:
    """
    分页响应
    
    Args:
        data: 数据列表
        page: 当前页码
        page_size: 每页大小
        total: 总记录数
        message: 响应消息
    
    Returns:
        Dict: 分页响应字典
    """
    total_pages = (total + page_size - 1) // page_size
    
    return success_response(
        data={
            'list': data,
            'pagination': {
                'page': page,
                'pageSize': page_size,
                'total': total,
                'totalPages': total_pages,
                'hasNext': page < total_pages,
                'hasPrev': page > 1
            }
        },
        message=message
    )


def validation_error_response(errors: list = None, message: str = None) -> Dict[str, Any]:
    """
    验证错误响应
    
    Args:
        errors: 验证错误列表
        message: 自定义错误消息
    
    Returns:
        Dict: 验证错误响应字典
    """
    return error_response(
        message=message or "数据验证失败",
        code=422,
        errors=errors
    )


def unauthorized_response(message: str = "未授权访问") -> Dict[str, Any]:
    """
    未授权响应
    
    Args:
        message: 错误消息
    
    Returns:
        Dict: 未授权响应字典
    """
    return error_response(
        message=message,
        code=401
    )


def forbidden_response(message: str = "权限不足") -> Dict[str, Any]:
    """
    禁止访问响应
    
    Args:
        message: 错误消息
    
    Returns:
        Dict: 禁止访问响应字典
    """
    return error_response(
        message=message,
        code=403
    )


def not_found_response(message: str = "资源不存在") -> Dict[str, Any]:
    """
    资源不存在响应
    
    Args:
        message: 错误消息
    
    Returns:
        Dict: 资源不存在响应字典
    """
    return error_response(
        message=message,
        code=404
    )


def server_error_response(message: str = "服务器内部错误") -> Dict[str, Any]:
    """
    服务器错误响应
    
    Args:
        message: 错误消息
    
    Returns:
        Dict: 服务器错误响应字典
    """
    return error_response(
        message=message,
        code=500
    )


def too_many_requests_response(message: str = "请求过于频繁") -> Dict[str, Any]:
    """
    请求过于频繁响应
    
    Args:
        message: 错误消息
    
    Returns:
        Dict: 请求过于频繁响应字典
    """
    return error_response(
        message=message,
        code=429
    )


class ResponseBuilder:
    """响应构建器类"""
    
    def __init__(self):
        self.reset()
    
    def reset(self):
        """重置构建器"""
        self._success = True
        self._data = None
        self._message = "操作成功"
        self._code = 200
        self._errors = None
        return self
    
    def success(self, success: bool = True):
        """设置成功状态"""
        self._success = success
        return self
    
    def with_data(self, data: Any):
        """设置数据"""
        self._data = data
        return self
    
    def with_message(self, message: str):
        """设置消息"""
        self._message = message
        return self
    
    def with_code(self, code: int):
        """设置状态码"""
        self._code = code
        return self
    
    def with_errors(self, errors: list):
        """设置错误信息"""
        self._errors = errors
        return self
    
    def build(self) -> Dict[str, Any]:
        """构建响应"""
        return standard_response(
            success=self._success,
            data=self._data,
            message=self._message,
            code=self._code,
            errors=self._errors
        )
    
    def to_json(self):
        """转换为JSON响应"""
        return jsonify(self.build())