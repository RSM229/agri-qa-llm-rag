#!/usr/bin/env python3
"""
模拟图像识别服务
当网络连接不可用或模型加载失败时提供模拟识别功能
"""

import os
import logging
import random
import time
from typing import Dict, List, Any, Union
from PIL import Image
import hashlib

logger = logging.getLogger(__name__)

class MockRecognitionService:
    """模拟图像识别服务"""
    
    def __init__(self):
        """初始化模拟服务"""
        self.diseases = [
            {
                "name": "稻瘟病",
                "confidence": 0.85,
                "features": "叶片出现褐色斑点，边缘有黄色晕圈",
                "severity": "中等",
                "suggestions": "使用杀菌剂如三环唑进行防治，注意田间通风透光"
            },
            {
                "name": "白粉病",
                "confidence": 0.78,
                "features": "叶片表面出现白色粉状霉层",
                "severity": "轻度",
                "suggestions": "使用硫磺制剂或唑类杀菌剂喷洒"
            },
            {
                "name": "蚜虫危害",
                "confidence": 0.92,
                "features": "叶片卷曲，有虫体和蜜露",
                "severity": "轻度",
                "suggestions": "使用吡虫啉等杀虫剂，注意保护天敌"
            },
            {
                "name": "霜霉病",
                "confidence": 0.81,
                "features": "叶片背面出现霜状霉层，正面黄化",
                "severity": "中等",
                "suggestions": "使用甲霜灵等杀菌剂，改善排水条件"
            },
            {
                "name": "炭疽病",
                "confidence": 0.76,
                "features": "果实或叶片出现圆形凹陷病斑，中央灰白色",
                "severity": "重度",
                "suggestions": "清除病株，使用多菌灵或甲基托布津防治"
            }
        ]
        
        self.crops = [
            {
                "name": "水稻",
                "confidence": 0.88,
                "features": "禾本科作物，叶片细长，有明显的叶鞘和叶片",
                "growth_stage": "分蘖期",
                "management_advice": "注意水肥管理，及时分蘖，防治病虫害"
            },
            {
                "name": "小麦",
                "confidence": 0.84,
                "features": "禾本科作物，叶片较水稻宽，有芒或无芒",
                "growth_stage": "拔节期",
                "management_advice": "控制氮肥，防止倒伏，做好锈病防治"
            },
            {
                "name": "玉米",
                "confidence": 0.91,
                "features": "高大禾本科作物，叶片宽大，有明显的雄穗和雌穗",
                "growth_stage": "抽雄期",
                "management_advice": "注意授粉条件，防治玉米螟，适时追肥"
            },
            {
                "name": "番茄",
                "confidence": 0.87,
                "features": "茄科作物，叶片羽状分裂，果实为浆果",
                "growth_stage": "开花期",
                "management_advice": "控制温度湿度，防治病毒病，适时整枝"
            },
            {
                "name": "黄瓜",
                "confidence": 0.82,
                "features": "葫芦科作物，叶片掌状浅裂，有卷须",
                "growth_stage": "结果期",
                "management_advice": "注意通风，防治霜霉病，及时采收"
            }
        ]
    
    def _get_image_hash(self, image: Union[str, bytes, Image.Image]) -> str:
        """获取图像的哈希值，用于一致性识别"""
        try:
            if isinstance(image, str):
                if os.path.exists(image):
                    with open(image, 'rb') as f:
                        img_data = f.read()
                else:
                    img_data = image.encode('utf-8')
            elif isinstance(image, bytes):
                img_data = image
            elif isinstance(image, Image.Image):
                import io
                buffer = io.BytesIO()
                image.save(buffer, format='PNG')
                img_data = buffer.getvalue()
            else:
                img_data = str(image).encode('utf-8')
            
            return hashlib.md5(img_data).hexdigest()
            
        except Exception as e:
            logger.warning(f"计算图像哈希失败: {e}")
            return "default"
    
    def _preprocess_image(self, image: Union[str, bytes, Image.Image]) -> Image.Image:
        """预处理图像"""
        try:
            if isinstance(image, str):
                if os.path.exists(image):
                    img = Image.open(image)
                else:
                    # 创建默认图像
                    img = Image.new('RGB', (224, 224), color='green')
            elif isinstance(image, bytes):
                img = Image.open(io.BytesIO(image))
            elif isinstance(image, Image.Image):
                img = image
            else:
                img = Image.new('RGB', (224, 224), color='green')
            
            # 转换为RGB模式
            if img.mode != 'RGB':
                img = img.convert('RGB')
            
            return img
            
        except Exception as e:
            logger.warning(f"图像预处理失败: {e}")
            return Image.new('RGB', (224, 224), color='green')
    
    def recognize_image(self, image: Union[str, bytes, Image.Image], 
                      task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """
        模拟图像识别
        
        Args:
            image: 图片数据
            task_type: 任务类型 ('disease', 'crop', 'general')
            **kwargs: 其他参数
            
        Returns:
            识别结果字典
        """
        start_time = time.time()
        inference_id = f"mock_{int(time.time() * 1000)}"
        
        try:
            # 预处理图像
            img = self._preprocess_image(image)
            
            # 获取图像哈希值
            img_hash = self._get_image_hash(image)
            
            # 基于哈希值选择一致性结果
            seed = int(img_hash[:8], 16) % 1000
            random.seed(seed)
            
            # 模拟处理时间
            processing_time = random.uniform(0.5, 2.0)
            time.sleep(processing_time)
            
            # 根据任务类型生成结果
            if task_type == 'disease':
                disease = random.choice(self.diseases)
                result = {
                    'success': True,
                    'disease_name': disease['name'],
                    'confidence': disease['confidence'] + random.uniform(-0.05, 0.05),
                    'features': disease['features'],
                    'severity': disease['severity'],
                    'suggestions': disease['suggestions'],
                    'model': 'Mock Recognition Service v1.0',
                    'task_type': task_type,
                    'inference_id': inference_id,
                    'raw_response': f"模拟识别结果：{disease['name']}",
                    'performance_metrics': {
                        'total_time': time.time() - start_time,
                        'processing_time': processing_time
                    },
                    'mock_mode': True
                }
                
            elif task_type == 'crop':
                crop = random.choice(self.crops)
                result = {
                    'success': True,
                    'crop_name': crop['name'],
                    'confidence': crop['confidence'] + random.uniform(-0.05, 0.05),
                    'features': crop['features'],
                    'growth_stage': crop['growth_stage'],
                    'management_advice': crop['management_advice'],
                    'model': 'Mock Recognition Service v1.0',
                    'task_type': task_type,
                    'inference_id': inference_id,
                    'raw_response': f"模拟识别结果：{crop['name']}",
                    'performance_metrics': {
                        'total_time': time.time() - start_time,
                        'processing_time': processing_time
                    },
                    'mock_mode': True
                }
                
            else:  # general
                result = {
                    'success': True,
                    'analysis': '这是一张农业相关的图片，显示了作物生长情况。建议关注作物的生长状态，及时进行田间管理，防治可能的病虫害问题。',
                    'model': 'Mock Recognition Service v1.0',
                    'task_type': task_type,
                    'inference_id': inference_id,
                    'raw_response': '模拟通用分析结果',
                    'performance_metrics': {
                        'total_time': time.time() - start_time,
                        'processing_time': processing_time
                    },
                    'mock_mode': True
                }
            
            logger.info(f"模拟识别成功 - ID: {inference_id}")
            logger.info(f"任务类型: {task_type}")
            if task_type == 'disease':
                logger.info(f"识别结果: {result.get('disease_name', 'N/A')}")
            elif task_type == 'crop':
                logger.info(f"识别结果: {result.get('crop_name', 'N/A')}")
            
            return result
            
        except Exception as e:
            logger.error(f"模拟识别失败: {e}")
            return {
                'success': False,
                'error': f"模拟识别失败: {str(e)}",
                'error_code': 'MOCK_RECOGNITION_ERROR',
                'model': 'Mock Recognition Service v1.0',
                'task_type': task_type,
                'inference_id': inference_id,
                'mock_mode': True
            }
    
    def get_model_info(self) -> Dict[str, Any]:
        """获取模拟模型信息"""
        return {
            'model_name': 'Mock Recognition Service',
            'model_type': 'MockVLModel',
            'device': 'cpu',
            'initialized': True,
            'processor_initialized': True,
            'initialization_time': 0.001,
            'inference_count': 0,
            'error_count': 0,
            'mock_mode': True,
            'description': '模拟图像识别服务，用于测试和演示',
            'supported_tasks': ['disease', 'crop', 'general'],
            'version': '1.0.0'
        }

# 全局模拟服务实例
_mock_service = None

def get_mock_service() -> MockRecognitionService:
    """获取模拟服务实例"""
    global _mock_service
    if _mock_service is None:
        _mock_service = MockRecognitionService()
    return _mock_service

def mock_recognize_image(image: Union[str, bytes, Image.Image], 
                        task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
    """
    便捷的模拟识别函数
    
    Args:
        image: 图片数据
        task_type: 任务类型
        **kwargs: 其他参数
        
    Returns:
        识别结果
    """
    service = get_mock_service()
    return service.recognize_image(image, task_type, **kwargs)