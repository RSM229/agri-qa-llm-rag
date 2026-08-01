
"""
多模型管理器
支持Qwen-VL、Deepseek-VL、ERNIE-VL等多种视觉语言模型
"""

import os
import logging
import time
import traceback
from typing import Dict, List, Any, Optional, Union
from abc import ABC, abstractmethod
from enum import Enum
import torch
from PIL import Image
from flask import current_app

logger = logging.getLogger(__name__)

class ModelType(Enum):
    """模型类型枚举"""
    QWEN_VL = "qwen_vl"
    QWEN3_VL = "qwen3_vl"
    DEEPSEEK_VL = "deepseek_vl"
    ERNIE_VL = "ernie_vl"
    MOBILENET_V3 = "mobilenet_v3"

class BaseModel(ABC):
    """模型基类"""
    
    def __init__(self, config: Dict = None):
        """初始化模型"""
        self.config = config or {}
        self.model = None
        self.processor = None
        self.device = None
        self.model_name = None
        self.initialized = False
        self.initialization_time = 0
        self.inference_count = 0
        self.error_count = 0
    
    @abstractmethod
    def _initialize_model(self):
        """初始化模型（子类实现）"""
        pass
    
    @abstractmethod
    def recognize_image(self, image: Union[str, bytes, Image.Image], 
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """识别图像（子类实现）"""
        pass
    
    def is_initialized(self) -> bool:
        """检查模型是否已初始化"""
        return self.initialized
    
    def get_model_info(self) -> Dict[str, Any]:
        """获取模型信息"""
        return {
            'model_name': self.model_name,
            'model_type': self.__class__.__name__,
            'device': self.device,
            'initialized': self.initialized,
            'processor_initialized': self.processor is not None,
            'initialization_time': self.initialization_time,
            'inference_count': self.inference_count,
            'error_count': self.error_count
        }

class QwenVLModel(BaseModel):
    """Qwen2.5-VL模型"""
    
    def __init__(self, config: Dict = None):
        super().__init__(config)
        self.model_instance = None
        self._initialize_model()
    
    def _initialize_model(self):
        """初始化Qwen2.5-VL模型"""
        from utils.qwen_model import QwenVLModel as OriginalQwenModel
        
        try:
            self.model_instance = OriginalQwenModel(self.config)
            self.model = self.model_instance.model
            self.processor = self.model_instance.processor
            self.device = self.model_instance.device
            self.model_name = self.model_instance.model_name
            self.initialized = True
            self.initialization_time = self.model_instance.initialization_time
            logger.info("Qwen2.5-VL模型初始化成功")
        except Exception as e:
            logger.error(f"Qwen2.5-VL模型初始化失败: {e}")
            # 不抛出异常，而是标记为未初始化
            self.initialized = False
    
    def recognize_image(self, image: Union[str, bytes, Image.Image],
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """使用Qwen2.5-VL识别图像"""
        if not self.initialized or not self.model_instance:
            return {
                'success': False,
                'error': 'Qwen2.5-VL模型未正确初始化',
                'error_code': 'MODEL_NOT_INITIALIZED',
                'model': self.model_name
            }
        
        return self.model_instance.recognize_image(image, task_type, **kwargs)

class Qwen3VLModel(BaseModel):
    """Qwen3-VL模型"""
    
    def __init__(self, config: Dict = None):
        super().__init__(config)
        self._initialize_model()
    
    def _initialize_model(self):
        """初始化Qwen3-VL模型"""
        start_time = time.time()
        try:
            # Qwen3-VL配置
            self.model_name = self.config.get('model_name') or \
                            os.getenv('QWEN3_MODEL_NAME', 'Qwen/Qwen-VL-Chat')
            
            self.device = self.config.get('device') or \
                        os.getenv('QWEN3_DEVICE', 'cuda' if torch.cuda.is_available() else 'cpu')
            
            # 这里应该根据实际的Qwen3-VL模型实现
            # 暂时使用Qwen2.5-VL的实现作为placeholder
            from utils.qwen_model import QwenVLModel as OriginalQwenModel
            
            qwen_config = self.config.copy()
            qwen_config['model_name'] = self.model_name
            qwen_config['device'] = self.device
            
            self.model_instance = OriginalQwenModel(qwen_config)
            self.model = self.model_instance.model
            self.processor = self.model_instance.processor
            self.device = self.model_instance.device
            self.initialized = True
            self.initialization_time = time.time() - start_time
            
            logger.info("Qwen3-VL模型初始化成功")
            logger.info(f"模型名称: {self.model_name}")
            logger.info(f"设备: {self.device}")
            
        except Exception as e:
            logger.error(f"Qwen3-VL模型初始化失败: {e}")
            raise
    
    def recognize_image(self, image: Union[str, bytes, Image.Image], 
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """使用Qwen3-VL识别图像"""
        if not self.initialized:
            return {
                'success': False,
                'error': '模型未初始化',
                'error_code': 'MODEL_NOT_INITIALIZED',
                'model': self.model_name
            }
        
        return self.model_instance.recognize_image(image, task_type, **kwargs)

class DeepseekVLModel(BaseModel):
    """Deepseek-VL模型"""
    
    def __init__(self, config: Dict = None):
        super().__init__(config)
        self._initialize_model()
    
    def _initialize_model(self):
        """初始化Deepseek-VL模型"""
        start_time = time.time()
        try:
            # Deepseek-VL配置
            self.model_name = self.config.get('model_name') or \
                            os.getenv('DEEPSEEK_MODEL_NAME', 'zamal/Deepseek-VL-1.3b-chat-4bit')
            
            self.device = self.config.get('device') or \
                        os.getenv('DEEPSEEK_DEVICE', 'cuda' if torch.cuda.is_available() else 'cpu')
            
            model_path = self.config.get('model_path') or \
                         os.getenv('DEEPSEEK_MODEL_PATH')
            
            use_local_model = self.config.get('use_local_model') or \
                             os.getenv('DEEPSEEK_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
            
            logger.info(f"开始加载Deepseek-VL模型")
            logger.info(f"模型名称: {self.model_name}")
            logger.info(f"设备: {self.device}")
            logger.info(f"使用本地模型: {use_local_model}")
            if model_path:
                logger.info(f"本地模型路径: {model_path}")
            
            # 检查CUDA可用性
            if self.device == 'cuda':
                if torch.cuda.is_available():
                    logger.info(f"CUDA可用，设备数量: {torch.cuda.device_count()}")
                else:
                    logger.warning("CUDA不可用，回退到CPU")
                    self.device = 'cpu'
            
            # 尝试使用特定的Deepseek-VL加载方法
            try:
                # 首先尝试使用Qwen2VLForConditionalGeneration（兼容模式）
                from transformers import Qwen2VLForConditionalGeneration, AutoProcessor
                
                if use_local_model and model_path and os.path.exists(model_path):
                    # 从本地路径加载模型
                    logger.info(f"从本地路径加载Deepseek-VL模型: {model_path}")
                    self.model = Qwen2VLForConditionalGeneration.from_pretrained(
                        model_path,
                        torch_dtype=torch.float16 if self.device == 'cuda' else torch.float32,
                        device_map="auto" if self.device == 'cuda' else None,
                        trust_remote_code=True,
                        local_files_only=True
                    )
                    self.processor = AutoProcessor.from_pretrained(
                        model_path,
                        trust_remote_code=True,
                        local_files_only=True
                    )
                else:
                    # 从HuggingFace Hub加载模型
                    logger.info(f"从HuggingFace Hub加载Deepseek-VL模型: {self.model_name}")
                    self.model = Qwen2VLForConditionalGeneration.from_pretrained(
                        self.model_name,
                        torch_dtype=torch.float16 if self.device == 'cuda' else torch.float32,
                        device_map="auto" if self.device == 'cuda' else None,
                        trust_remote_code=True
                    )
                    self.processor = AutoProcessor.from_pretrained(
                        self.model_name,
                        trust_remote_code=True
                    )
                
            except Exception as e1:
                logger.warning(f"Qwen2VL加载方式失败: {e1}")
                # 回退到通用的AutoModelForCausalLM
                try:
                    from transformers import AutoProcessor, AutoModelForCausalLM
                    
                    if use_local_model and model_path and os.path.exists(model_path):
                        logger.info(f"使用AutoModel从本地路径加载模型: {model_path}")
                        self.model = AutoModelForCausalLM.from_pretrained(
                            model_path,
                            torch_dtype=torch.float16 if self.device == 'cuda' else torch.float32,
                            device_map="auto" if self.device == 'cuda' else None,
                            trust_remote_code=True,
                            local_files_only=True
                        )
                        self.processor = AutoProcessor.from_pretrained(
                            model_path,
                            trust_remote_code=True,
                            local_files_only=True
                        )
                    else:
                        logger.info(f"使用AutoModel从HuggingFace Hub加载模型: {self.model_name}")
                        self.model = AutoModelForCausalLM.from_pretrained(
                            self.model_name,
                            torch_dtype=torch.float16 if self.device == 'cuda' else torch.float32,
                            device_map="auto" if self.device == 'cuda' else None,
                            trust_remote_code=True
                        )
                        self.processor = AutoProcessor.from_pretrained(
                            self.model_name,
                            trust_remote_code=True
                        )
                except Exception as e2:
                    logger.error(f"所有加载方式都失败: {e2}")
                    raise Exception(f"模型加载失败: {e2}")
            
            if self.device == 'cpu':
                self.model = self.model.to(self.device)
            
            self.model.eval()
            self.initialized = True
            self.initialization_time = time.time() - start_time
            
            logger.info("Deepseek-VL模型初始化成功")
            logger.info(f"初始化耗时: {self.initialization_time:.2f}秒")
            
        except Exception as e:
            logger.error(f"Deepseek-VL模型初始化失败: {e}")
            logger.error(f"错误堆栈: {traceback.format_exc()}")
            # 不抛出异常，而是标记为未初始化
            self.initialized = False
    
    def recognize_image(self, image: Union[str, bytes, Image.Image], 
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """使用Deepseek-VL识别图像"""
        if not self.initialized:
            return {
                'success': False,
                'error': '模型未初始化',
                'error_code': 'MODEL_NOT_INITIALIZED',
                'model': self.model_name
            }
        
        start_time = time.time()
        inference_id = f"deepseek_{int(time.time() * 1000)}"
        
        try:
            # 预处理图像
            img = self._preprocess_image(image)
            
            # 创建提示词
            prompt = self._create_prompt(task_type)
            
            # 构建消息（Deepseek-VL格式）
            messages = [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image", "image": img}
                    ]
                }
            ]
            
            # 处理输入
            try:
                # 尝试使用类似Qwen的处理方式
                text = self.processor.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True
                )
                
                # 处理图像信息
                image_inputs, video_inputs = self.processor.process_vision_info(messages)
                inputs = self.processor(
                    text=[text],
                    images=image_inputs,
                    videos=video_inputs,
                    padding=True,
                    return_tensors="pt",
                )
                inputs = inputs.to(self.device)
                
            except Exception as e:
                # 如果上述方法失败，尝试简单的处理方式
                logger.warning(f"标准处理失败，尝试简化处理: {e}")
                inputs = self.processor(
                    text=[prompt],
                    images=[img],
                    return_tensors="pt",
                    padding=True
                )
                inputs = inputs.to(self.device)
            
            # 生成响应
            with torch.no_grad():
                generated_ids = self.model.generate(
                    **inputs,
                    max_new_tokens=kwargs.get('max_tokens', 1024),
                    temperature=kwargs.get('temperature', 0.7),
                    top_p=kwargs.get('top_p', 0.9),
                    do_sample=kwargs.get('do_sample', True),
                    pad_token_id=self.processor.tokenizer.eos_token_id,
                    eos_token_id=self.processor.tokenizer.eos_token_id
                )
            
            # 后处理输出
            generated_ids_trimmed = [
                out_ids[len(in_ids):] for in_ids, out_ids in zip(inputs.input_ids, generated_ids)
            ]
            
            output_text = self.processor.batch_decode(
                generated_ids_trimmed,
                skip_special_tokens=True,
                clean_up_tokenization_spaces=False
            )[0]
            
            # 解析结果
            result = self._parse_recognition_result(output_text, task_type)
            
            # 添加模型信息
            result.update({
                'model': self.model_name,
                'task_type': task_type,
                'raw_response': output_text,
                'inference_id': inference_id,
                'performance_metrics': {
                    'total_time': time.time() - start_time
                }
            })
            
            self.inference_count += 1
            logger.info(f"Deepseek-VL识别成功: {result.get('disease_name', 'N/A')}")
            
            return result
            
        except Exception as e:
            self.error_count += 1
            logger.error(f"Deepseek-VL识别失败: {e}")
            return {
                'success': False,
                'error': f"Deepseek-VL识别失败: {str(e)}",
                'error_code': 'INFERENCE_ERROR',
                'model': self.model_name,
                'inference_id': inference_id
            }
    
    def _preprocess_image(self, image: Union[str, bytes, Image.Image]) -> Image.Image:
        """预处理图像"""
        from io import BytesIO
        
        try:
            if isinstance(image, str):
                if os.path.exists(image):
                    img = Image.open(image)
                else:
                    raise ValueError(f"图片路径不存在: {image}")
            elif isinstance(image, bytes):
                img = Image.open(BytesIO(image))
            elif isinstance(image, Image.Image):
                img = image
            else:
                raise ValueError("不支持的图片格式")
            
            # 转换为RGB模式
            if img.mode != 'RGB':
                img = img.convert('RGB')
            
            # 调整图片大小
            max_size = 1024
            if max(img.size) > max_size:
                ratio = max_size / max(img.size)
                new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
                img = img.resize(new_size, Image.Resampling.LANCZOS)
            
            return img
            
        except Exception as e:
            logger.error(f"图像预处理失败: {e}")
            raise
    
    def _create_prompt(self, task_type: str = 'disease') -> str:
        """创建提示词"""
        prompts = {
            'disease': """你是一位专业的农业病虫害识别专家。请仔细分析这张农作物的图片，识别可能存在的病虫害问题。

请按照以下格式回答：
1. 病虫害名称：[识别出的病虫害名称]
2. 识别置信度：[0-1之间的数值]
3. 主要特征：[描述图片中观察到的病虫害特征]
4. 发病程度：[轻/中/重]
5. 防治建议：[提供具体的防治方法和建议]

请用中文回答，语言要准确、专业，适合农业从业者理解。""",
            
            'crop': """你是一位专业的农作物识别专家。请仔细分析这张图片，识别其中的农作物种类。

请按照以下格式回答：
1. 作物名称：[识别出的农作物名称]
2. 识别置信度：[0-1之间的数值]
3. 识别特征：[描述用于识别的主要特征]
4. 生长阶段：[描述作物的生长阶段]
5. 管理建议：[提供相关的种植管理建议]

请用中文回答，语言要准确、专业。""",
            
            'general': """你是一位专业的农业图像分析专家。请仔细分析这张农业相关的图片，提供专业的分析和建议。

请用中文回答，语言要准确、专业，适合农业从业者理解。"""
        }
        
        return prompts.get(task_type, prompts['general'])
    
    def _parse_recognition_result(self, response_text: str, task_type: str) -> Dict[str, Any]:
        """解析识别结果"""
        try:
            result = {
                'success': True,
                'disease_name': '',
                'confidence': 0.0,
                'features': '',
                'severity': '',
                'suggestions': '',
                'crop_name': '',
                'growth_stage': '',
                'management_advice': ''
            }
            
            if task_type == 'disease':
                lines = response_text.split('\n')
                for line in lines:
                    line = line.strip()
                    if '病虫害名称：' in line:
                        result['disease_name'] = line.split('病虫害名称：')[-1].strip()
                    elif '识别置信度：' in line:
                        try:
                            confidence_str = line.split('识别置信度：')[-1].strip()
                            result['confidence'] = float(confidence_str)
                        except ValueError:
                            pass
                    elif '主要特征：' in line:
                        result['features'] = line.split('主要特征：')[-1].strip()
                    elif '发病程度：' in line:
                        result['severity'] = line.split('发病程度：')[-1].strip()
                    elif '防治建议：' in line:
                        result['suggestions'] = line.split('防治建议：')[-1].strip()
            
            elif task_type == 'crop':
                lines = response_text.split('\n')
                for line in lines:
                    line = line.strip()
                    if '作物名称：' in line:
                        result['crop_name'] = line.split('作物名称：')[-1].strip()
                    elif '识别置信度：' in line:
                        try:
                            confidence_str = line.split('识别置信度：')[-1].strip()
                            result['confidence'] = float(confidence_str)
                        except ValueError:
                            pass
                    elif '识别特征：' in line:
                        result['features'] = line.split('识别特征：')[-1].strip()
                    elif '生长阶段：' in line:
                        result['growth_stage'] = line.split('生长阶段：')[-1].strip()
                    elif '管理建议：' in line:
                        result['management_advice'] = line.split('管理建议：')[-1].strip()
            
            else:
                result['analysis'] = response_text
            
            return result
            
        except Exception as e:
            logger.error(f"结果解析失败: {e}")
            return {
                'success': False,
                'error': f"结果解析失败: {str(e)}",
                'raw_response': response_text
            }

class ERNIEVLModel(BaseModel):
    """ERNIE-VL模型"""
    
    def __init__(self, config: Dict = None):
        super().__init__(config)
        self._initialize_model()
    
    def _initialize_model(self):
        """初始化ERNIE-VL模型"""
        start_time = time.time()
        try:
            # ERNIE-VL配置
            self.model_name = self.config.get('model_name') or \
                            os.getenv('ERNIE_MODEL_NAME', 'PaddlePaddle/ERNIE-ViL-2.0')
            
            self.device = self.config.get('device') or \
                        os.getenv('ERNIE_DEVICE', 'cuda' if torch.cuda.is_available() else 'cpu')
            
            # 这里应该根据实际的ERNIE-VL模型实现
            # 暂时使用placeholder
            logger.info(f"开始加载ERNIE-VL模型: {self.model_name}")
            
            # 检查是否安装了paddlepaddle
            try:
                import paddle
                from paddlenlp.transformers import ErnieViLModel, ErnieViLProcessor
            except ImportError:
                logger.warning("未安装paddlepaddle，ERNIE-VL模型暂时不可用")
                self.initialized = False
                return
            
            # 加载模型和处理器
            self.model = ErnieViLModel.from_pretrained(self.model_name)
            self.processor = ErnieViLProcessor.from_pretrained(self.model_name)
            
            self.initialized = True
            self.initialization_time = time.time() - start_time
            
            logger.info("ERNIE-VL模型初始化成功")
            logger.info(f"模型名称: {self.model_name}")
            logger.info(f"设备: {self.device}")
            
        except Exception as e:
            logger.error(f"ERNIE-VL模型初始化失败: {e}")
            logger.error(f"错误堆栈: {traceback.format_exc()}")
            # 不抛出异常，而是标记为未初始化
            self.initialized = False
    
    def recognize_image(self, image: Union[str, bytes, Image.Image], 
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """使用ERNIE-VL识别图像"""
        if not self.initialized:
            return {
                'success': False,
                'error': 'ERNIE-VL模型未正确初始化，可能需要安装paddlepaddle',
                'error_code': 'MODEL_NOT_INITIALIZED',
                'model': self.model_name
            }
        
        # 这里应该实现ERNIE-VL的识别逻辑
        # 暂时返回模拟结果
        return {
            'success': True,
            'disease_name': 'ERNIE-VL模拟识别',
            'confidence': 0.8,
            'features': 'ERNIE-VL特征提取',
            'severity': '中',
            'suggestions': '请安装paddlepaddle以使用ERNIE-VL模型',
            'model': self.model_name,
            'task_type': task_type,
            'raw_response': 'ERNIE-VL模型响应（需要完整实现）'
        }

class MobileNetV3Model(BaseModel):
    """MobileNetV3图像分类模型"""
    
    DISEASE_CLASSES = [
        '水稻稻瘟病', '水稻纹枯病', '水稻白叶枯病', '水稻稻飞虱', '水稻螟虫',
        '小麦白粉病', '小麦锈病', '小麦赤霉病', '小麦蚜虫', '小麦红蜘蛛',
        '玉米大斑病', '玉米小斑病', '玉米锈病', '玉米螟', '玉米蚜虫',
        '番茄晚疫病', '番茄早疫病', '番茄灰霉病', '番茄叶霉病', '番茄蚜虫',
        '黄瓜霜霉病', '黄瓜白粉病', '黄瓜炭疽病', '黄瓜细菌性角斑病', '黄瓜蚜虫',
        '苹果腐烂病', '苹果斑点落叶病', '苹果轮纹病', '苹果白粉病', '苹果红蜘蛛',
        '柑橘黄龙病', '柑橘溃疡病', '柑橘炭疽病', '柑橘红蜘蛛', '柑橘潜叶蛾',
        '葡萄霜霉病', '葡萄白粉病', '葡萄炭疽病', '葡萄黑痘病', '葡萄蚜虫',
        '正常作物'
    ]
    
    def __init__(self, config: Dict = None):
        super().__init__(config)
        self._initialize_model()
    
    def _initialize_model(self):
        """初始化MobileNetV3模型"""
        start_time = time.time()
        try:
            self.model_name = self.config.get('model_name') or \
                            os.getenv('MOBILENET_MODEL_NAME', 'mobilenet_v3_large')
            
            self.device = self.config.get('device') or \
                        os.getenv('MOBILENET_DEVICE', 'cuda' if torch.cuda.is_available() else 'cpu')
            
            self.num_classes = self.config.get('num_classes', len(self.DISEASE_CLASSES))
            
            logger.info(f"开始加载MobileNetV3模型")
            logger.info(f"模型名称: {self.model_name}")
            logger.info(f"设备: {self.device}")
            logger.info(f"类别数量: {self.num_classes}")
            
            if self.device == 'cuda':
                if torch.cuda.is_available():
                    logger.info(f"CUDA可用，设备数量: {torch.cuda.device_count()}")
                else:
                    logger.warning("CUDA不可用，回退到CPU")
                    self.device = 'cpu'
            
            try:
                from torchvision import models
                from torchvision.transforms import Compose, Resize, CenterCrop, ToTensor, Normalize
                
                if self.model_name == 'mobilenet_v3_large':
                    self.model = models.mobilenet_v3_large(pretrained=True)
                elif self.model_name == 'mobilenet_v3_small':
                    self.model = models.mobilenet_v3_small(pretrained=True)
                else:
                    self.model = models.mobilenet_v3_large(pretrained=True)
                
                num_ftrs = self.model.classifier[-1].in_features
                self.model.classifier[-1] = torch.nn.Linear(num_ftrs, self.num_classes)
                
                self.transform = Compose([
                    Resize(256),
                    CenterCrop(224),
                    ToTensor(),
                    Normalize(mean=[0.485, 0.456, 0.406],
                             std=[0.229, 0.224, 0.225])
                ])
                
                if self.device == 'cpu':
                    self.model = self.model.to(self.device)
                
                self.model.eval()
                self.initialized = True
                self.initialization_time = time.time() - start_time
                
                logger.info("MobileNetV3模型初始化成功")
                logger.info(f"初始化耗时: {self.initialization_time:.2f}秒")
                
            except ImportError:
                logger.warning("未安装torchvision，MobileNetV3模型暂时不可用")
                self.initialized = False
            except Exception as e:
                logger.error(f"MobileNetV3模型初始化失败: {e}")
                logger.error(f"错误堆栈: {traceback.format_exc()}")
                self.initialized = False
                
        except Exception as e:
            logger.error(f"MobileNetV3模型初始化异常: {e}")
            self.initialized = False
    
    def recognize_image(self, image: Union[str, bytes, Image.Image],
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """使用MobileNetV3识别图像"""
        if not self.initialized:
            return {
                'success': False,
                'error': 'MobileNetV3模型未正确初始化，可能需要安装torchvision',
                'error_code': 'MODEL_NOT_INITIALIZED',
                'model': self.model_name
            }
        
        start_time = time.time()
        inference_id = f"mobilenet_{int(time.time() * 1000)}"
        
        try:
            img = self._preprocess_image(image)
            
            input_tensor = self.transform(img).unsqueeze(0).to(self.device)
            
            with torch.no_grad():
                outputs = self.model(input_tensor)
                probabilities = torch.nn.functional.softmax(outputs, dim=1)
                confidence, predicted_idx = torch.max(probabilities, 1)
                
                confidence = confidence.item()
                predicted_idx = predicted_idx.item()
                
                top_k = kwargs.get('top_k', 3)
                top_probs, top_indices = torch.topk(probabilities, top_k)
                top_probs = top_probs.squeeze().tolist()
                top_indices = top_indices.squeeze().tolist()
                
                top_predictions = []
                for idx, prob in zip(top_indices, top_probs):
                    if idx < len(self.DISEASE_CLASSES):
                        top_predictions.append({
                            'disease_name': self.DISEASE_CLASSES[idx],
                            'confidence': prob
                        })
            
            disease_name = self.DISEASE_CLASSES[predicted_idx] if predicted_idx < len(self.DISEASE_CLASSES) else '未知'
            
            result = {
                'success': True,
                'disease_name': disease_name,
                'confidence': confidence,
                'features': '',
                'severity': self._estimate_severity(confidence),
                'suggestions': self._get_suggestions(disease_name, confidence),
                'crop_name': self._extract_crop_name(disease_name),
                'growth_stage': '',
                'management_advice': '',
                'model': self.model_name,
                'task_type': task_type,
                'inference_id': inference_id,
                'performance_metrics': {
                    'total_time': time.time() - start_time,
                    'top_k_predictions': top_predictions
                },
                'raw_response': f"识别结果: {disease_name} (置信度: {confidence:.2f})"
            }
            
            self.inference_count += 1
            logger.info(f"MobileNetV3识别成功: {disease_name} (置信度: {confidence:.2f})")
            
            return result
            
        except Exception as e:
            self.error_count += 1
            logger.error(f"MobileNetV3识别失败: {e}")
            return {
                'success': False,
                'error': f"MobileNetV3识别失败: {str(e)}",
                'error_code': 'INFERENCE_ERROR',
                'model': self.model_name,
                'inference_id': inference_id
            }
    
    def _preprocess_image(self, image: Union[str, bytes, Image.Image]) -> Image.Image:
        """预处理图像"""
        from io import BytesIO
        
        try:
            if isinstance(image, str):
                if os.path.exists(image):
                    img = Image.open(image)
                else:
                    raise ValueError(f"图片路径不存在: {image}")
            elif isinstance(image, bytes):
                img = Image.open(BytesIO(image))
            elif isinstance(image, Image.Image):
                img = image
            else:
                raise ValueError("不支持的图片格式")
            
            if img.mode != 'RGB':
                img = img.convert('RGB')
            
            return img
            
        except Exception as e:
            logger.error(f"图像预处理失败: {e}")
            raise
    
    def _estimate_severity(self, confidence: float) -> str:
        """根据置信度估计严重程度"""
        if confidence >= 0.9:
            return '重'
        elif confidence >= 0.7:
            return '中'
        elif confidence >= 0.5:
            return '轻'
        else:
            return '不确定'
    
    def _get_suggestions(self, disease_name: str, confidence: float) -> str:
        """获取防治建议"""
        if disease_name == '正常作物':
            return '作物生长正常，无需特殊处理。建议定期观察，及时预防病虫害。'
        
        suggestions_map = {
            '水稻稻瘟病': '1. 选用抗病品种\n2. 合理密植，避免过度施肥\n3. 发病初期使用三环唑、稻瘟灵等药剂喷雾\n4. 及时清除病株',
            '水稻纹枯病': '1. 合理密植，改善通风透光\n2. 科学施肥，避免偏施氮肥\n3. 发病初期使用井冈霉素、噻呋酰胺等药剂\n4. 打捞水面菌核',
            '水稻白叶枯病': '1. 选用抗病品种\n2. 种子消毒处理\n3. 发病初期使用叶枯唑、噻霉酮等药剂\n4. 加强田间排水',
            '水稻稻飞虱': '1. 排水露田，降低田间湿度\n2. 使用吡蚜酮、噻虫嗪等药剂喷雾\n3. 保护天敌，如青蛙、蜘蛛',
            '水稻螟虫': '1. 深水灭蛹\n2. 使用氯虫苯甲酰胺、甲维盐等药剂\n3. 安装杀虫灯诱杀成虫',
            '小麦白粉病': '1. 选用抗病品种\n2. 合理密植，加强通风\n3. 发病初期使用三唑酮、戊唑醇等药剂\n4. 及时清除病株',
            '小麦锈病': '1. 选用抗病品种\n2. 药剂拌种\n3. 发病初期使用三唑酮、丙环唑等药剂\n4. 合理施肥',
            '小麦赤霉病': '1. 选用抗病品种\n2. 扬花期喷药预防\n3. 使用多菌灵、戊唑醇等药剂\n4. 及时收获，避免穗发芽',
            '小麦蚜虫': '1. 选用抗蚜品种\n2. 使用吡虫啉、啶虫脒等药剂\n3. 保护天敌\n4. 合理密植',
            '小麦红蜘蛛': '1. 浇水震落\n2. 使用哒螨灵、阿维菌素等药剂\n3. 合理施肥，增强抗性',
            '玉米大斑病': '1. 选用抗病品种\n2. 轮作倒茬\n3. 发病初期使用苯醚甲环唑、嘧菌酯等药剂\n4. 及时清除病株',
            '玉米小斑病': '1. 选用抗病品种\n2. 合理密植\n3. 发病初期使用苯醚甲环唑、丙环唑等药剂\n4. 加强田间管理',
            '玉米锈病': '1. 选用抗病品种\n2. 合理密植\n3. 发病初期使用三唑酮、戊唑醇等药剂\n4. 及时清除病株',
            '玉米螟': '1. 安装杀虫灯\n2. 使用氯虫苯甲酰胺、毒死蜱等药剂\n3. 生物防治：释放赤眼蜂',
            '玉米蚜虫': '1. 使用吡虫啉、啶虫脒等药剂\n2. 保护天敌\n3. 及时清除杂草',
            '番茄晚疫病': '1. 选用抗病品种\n2. 轮作倒茬\n3. 发病初期使用甲霜灵锰锌、霜霉威等药剂\n4. 加强通风透光',
            '番茄早疫病': '1. 选用抗病品种\n2. 轮作倒茬\n3. 发病初期使用代森锰锌、苯醚甲环唑等药剂\n4. 及时清除病叶',
            '番茄灰霉病': '1. 加强通风，降低湿度\n2. 及时清除病花病果\n3. 使用腐霉利、异菌脲等药剂\n4. 避免连作',
            '番茄叶霉病': '1. 选用抗病品种\n2. 加强通风\n3. 发病初期使用腈菌唑、氟硅唑等药剂\n4. 及时清除病叶',
            '番茄蚜虫': '1. 使用吡虫啉、啶虫脒等药剂\n2. 安装黄板诱杀\n3. 保护天敌',
            '黄瓜霜霉病': '1. 选用抗病品种\n2. 加强通风，降低湿度\n3. 发病初期使用甲霜灵锰锌、烯酰吗啉等药剂\n4. 避免连作',
            '黄瓜白粉病': '1. 选用抗病品种\n2. 加强通风\n3. 发病初期使用三唑酮、腈菌唑等药剂\n4. 及时清除病叶',
            '黄瓜炭疽病': '1. 种子消毒\n2. 轮作倒茬\n3. 发病初期使用代森锰锌、苯醚甲环唑等药剂\n4. 避免高温高湿',
            '黄瓜细菌性角斑病': '1. 种子消毒\n2. 轮作倒茬\n3. 使用氢氧化铜、噻霉酮等药剂\n4. 加强通风',
            '黄瓜蚜虫': '1. 使用吡虫啉、啶虫脒等药剂\n2. 安装黄板诱杀\n3. 保护天敌',
            '苹果腐烂病': '1. 加强栽培管理，增强树势\n2. 刮除病斑，涂抹药剂\n3. 使用戊唑醇、噻霉酮等药剂\n4. 及时清除病枝',
            '苹果斑点落叶病': '1. 及时清除病叶\n2. 加强通风透光\n3. 发病初期使用代森锰锌、苯醚甲环唑等药剂\n4. 合理修剪',
            '苹果轮纹病': '1. 刮除病瘤\n2. 树干涂白\n3. 发病初期使用戊唑醇、苯醚甲环唑等药剂\n4. 加强栽培管理',
            '苹果白粉病': '1. 及时清除病芽病梢\n2. 加强通风透光\n3. 发病初期使用三唑酮、腈菌唑等药剂\n4. 合理修剪',
            '苹果红蜘蛛': '1. 冬季刮皮\n2. 春季喷药\n3. 使用哒螨灵、螺螨酯等药剂\n4. 保护天敌',
            '柑橘黄龙病': '1. 严格检疫\n2. 种植无病苗木\n3. 彻底防治木虱\n4. 及时挖除病株',
            '柑橘溃疡病': '1. 严格检疫\n2. 选用抗病品种\n3. 新梢期喷药保护\n4. 使用噻菌铜、春雷霉素等药剂',
            '柑橘炭疽病': '1. 加强栽培管理\n2. 及时清除病果病叶\n3. 发病初期使用代森锰锌、苯醚甲环唑等药剂\n4. 合理施肥',
            '柑橘红蜘蛛': '1. 冬季清园\n2. 保护天敌\n3. 使用哒螨灵、螺螨酯等药剂\n4. 合理用药',
            '柑橘潜叶蛾': '1. 统一放梢\n2. 新梢期喷药\n3. 使用氯氟氰菊酯、甲维盐等药剂\n4. 及时清除虫叶',
            '葡萄霜霉病': '1. 加强通风透光\n2. 及时清除病叶\n3. 发病初期使用甲霜灵锰锌、烯酰吗啉等药剂\n4. 合理施肥',
            '葡萄白粉病': '1. 加强通风\n2. 及时清除病叶\n3. 发病初期使用三唑酮、腈菌唑等药剂\n4. 合理修剪',
            '葡萄炭疽病': '1. 及时清除病果\n2. 套袋保护\n3. 发病初期使用代森锰锌、苯醚甲环唑等药剂\n4. 合理施肥',
            '葡萄黑痘病': '1. 冬季清园\n2. 新梢期喷药保护\n3. 使用代森锰锌、苯醚甲环唑等药剂\n4. 合理修剪',
            '葡萄蚜虫': '1. 使用吡虫啉、啶虫脒等药剂\n2. 保护天敌\n3. 及时清除杂草'
        }
        
        if disease_name in suggestions_map:
            return suggestions_map[disease_name]
        
        return f'识别到{disease_name}，建议及时咨询专业农技人员进行确诊和防治。'
    
    def _extract_crop_name(self, disease_name: str) -> str:
        """从病害名称中提取作物名称"""
        crop_map = {
            '水稻': ['水稻'],
            '小麦': ['小麦'],
            '玉米': ['玉米'],
            '番茄': ['番茄'],
            '黄瓜': ['黄瓜'],
            '苹果': ['苹果'],
            '柑橘': ['柑橘'],
            '葡萄': ['葡萄']
        }
        
        for crop, keywords in crop_map.items():
            if any(keyword in disease_name for keyword in keywords):
                return crop
        
        return '未知'

class ModelManager:
    """模型管理器"""
    
    def __init__(self):
        self.models: Dict[ModelType, BaseModel] = {}
        self.default_model = ModelType.MOBILENET_V3
    
    def initialize_model(self, model_type: ModelType, config: Dict = None) -> bool:
        """初始化指定模型"""
        try:
            if model_type in self.models:
                logger.info(f"模型 {model_type.value} 已存在")
                return True
            
            model_classes = {
                ModelType.QWEN_VL: QwenVLModel,
                ModelType.QWEN3_VL: Qwen3VLModel,
                ModelType.DEEPSEEK_VL: DeepseekVLModel,
                ModelType.ERNIE_VL: ERNIEVLModel,
                ModelType.MOBILENET_V3: MobileNetV3Model
            }
            
            model_class = model_classes.get(model_type)
            if not model_class:
                logger.error(f"不支持的模型类型: {model_type}")
                return False
            
            logger.info(f"开始初始化模型: {model_type.value}")
            model = model_class(config)
            
            if model.is_initialized():
                self.models[model_type] = model
                logger.info(f"模型 {model_type.value} 初始化成功")
                return True
            else:
                logger.error(f"模型 {model_type.value} 初始化失败")
                return False
                
        except Exception as e:
            logger.error(f"初始化模型 {model_type.value} 失败: {e}")
            return False
    
    def get_model(self, model_type: ModelType = None) -> Optional[BaseModel]:
        """获取模型实例"""
        if model_type is None:
            model_type = self.default_model
        
        return self.models.get(model_type)
    
    def recognize_image(self, image: Union[str, bytes, Image.Image], 
                       model_type: ModelType = None, 
                       task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
        """使用指定模型识别图像"""
        if model_type is None:
            model_type = self.default_model
        
        model = self.get_model(model_type)
        if not model:
            return {
                'success': False,
                'error': f'模型 {model_type.value} 未初始化',
                'error_code': 'MODEL_NOT_AVAILABLE'
            }
        
        return model.recognize_image(image, task_type, **kwargs)
    
    def get_available_models(self) -> List[Dict[str, Any]]:
        """获取所有可用模型的信息"""
        models_info = []
        for model_type, model in self.models.items():
            info = {
                'type': model_type.value,
                'name': model_type.name,
                'info': model.get_model_info()
            }
            models_info.append(info)
        return models_info
    
    def set_default_model(self, model_type: ModelType):
        """设置默认模型"""
        if model_type in self.models:
            self.default_model = model_type
            logger.info(f"默认模型已设置为: {model_type.value}")
        else:
            logger.error(f"模型 {model_type.value} 未初始化，无法设为默认")

# 全局模型管理器实例
_model_manager = None

def get_model_manager() -> ModelManager:
    """获取全局模型管理器实例"""
    global _model_manager
    if _model_manager is None:
        _model_manager = ModelManager()
    return _model_manager

def initialize_all_models(config: Dict = None):
    """初始化所有可用模型"""
    global _model_manager
    if _model_manager is None:
        _model_manager = ModelManager()
    
    model_configs = config or {}
    
    # 为每个模型准备配置
    def get_model_config(model_type: ModelType):
        """获取模型配置"""
        base_config = model_configs.get(model_type.value.replace('_vl', '_vl'), {})
        
        # 从环境变量获取配置
        if model_type == ModelType.QWEN_VL:
            return {
                'model_name': os.getenv('QWEN_MODEL_NAME', 'Qwen/Qwen2.5-VL-7B-Instruct'),
                'model_path': os.getenv('QWEN_MODEL_PATH'),
                'device': os.getenv('QWEN_DEVICE', 'cpu'),
                'use_local_model': os.getenv('QWEN_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes'],
                **base_config
            }
        elif model_type == ModelType.QWEN3_VL:
            return {
                'model_name': os.getenv('QWEN3_MODEL_NAME', 'Qwen/Qwen-VL-Chat'),
                'model_path': os.getenv('QWEN3_MODEL_PATH'),
                'device': os.getenv('QWEN3_DEVICE', 'cpu'),
                'use_local_model': os.getenv('QWEN3_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes'],
                **base_config
            }
        elif model_type == ModelType.DEEPSEEK_VL:
            return {
                'model_name': os.getenv('DEEPSEEK_MODEL_NAME', 'zamal/Deepseek-VL-1.3b-chat-4bit'),
                'model_path': os.getenv('DEEPSEEK_MODEL_PATH'),
                'device': os.getenv('DEEPSEEK_DEVICE', 'cpu'),
                'use_local_model': os.getenv('DEEPSEEK_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes'],
                **base_config
            }
        elif model_type == ModelType.ERNIE_VL:
            return {
                'model_name': os.getenv('ERNIE_MODEL_NAME', 'PaddlePaddle/ERNIE-ViL-2.0'),
                'model_path': os.getenv('ERNIE_MODEL_PATH'),
                'device': os.getenv('ERNIE_DEVICE', 'cpu'),
                'use_local_model': os.getenv('ERNIE_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes'],
                **base_config
            }
        elif model_type == ModelType.MOBILENET_V3:
            return {
                'model_name': os.getenv('MOBILENET_MODEL_NAME', 'mobilenet_v3_large'),
                'device': os.getenv('MOBILENET_DEVICE', 'cpu'),
                **base_config
            }
        else:
            return base_config
    
    # 设置默认模型
    default_model_name = os.getenv('DEFAULT_VL_MODEL', 'mobilenet_v3')
    try:
        default_model = ModelType(default_model_name)
        _model_manager.default_model = default_model
        logger.info(f"默认模型设置为: {default_model.value}")
    except ValueError:
        logger.warning(f"无效的默认模型名称: {default_model_name}，使用默认的 mobilenet_v3")
        _model_manager.default_model = ModelType.MOBILENET_V3
    
    # 根据环境变量决定是否初始化各个模型
    models_to_init = []
    
    # MobileNetV3始终初始化（轻量级，不需要本地模型文件）
    models_to_init.append(ModelType.MOBILENET_V3)
    
    # QwenVL - 只有启用本地模型且路径有效时才初始化
    qwen_use_local = os.getenv('QWEN_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    qwen_model_path = os.getenv('QWEN_MODEL_PATH')
    if qwen_use_local and qwen_model_path and os.path.exists(qwen_model_path):
        models_to_init.append(ModelType.QWEN_VL)
    else:
        logger.info(f"跳过QwenVL模型初始化: use_local={qwen_use_local}, path_valid={bool(qwen_model_path and os.path.exists(qwen_model_path) if qwen_model_path else False)}")
    
    # Qwen3VL - 只有启用本地模型且路径有效时才初始化
    qwen3_use_local = os.getenv('QWEN3_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    qwen3_model_path = os.getenv('QWEN3_MODEL_PATH')
    if qwen3_use_local and qwen3_model_path and os.path.exists(qwen3_model_path):
        models_to_init.append(ModelType.QWEN3_VL)
    else:
        logger.info(f"跳过Qwen3VL模型初始化: use_local={qwen3_use_local}, path_valid={bool(qwen3_model_path and os.path.exists(qwen3_model_path) if qwen3_model_path else False)}")
    
    # DeepSeekVL - 只有启用本地模型且路径有效时才初始化
    deepseek_use_local = os.getenv('DEEPSEEK_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    deepseek_model_path = os.getenv('DEEPSEEK_MODEL_PATH')
    if deepseek_use_local and deepseek_model_path and os.path.exists(deepseek_model_path):
        models_to_init.append(ModelType.DEEPSEEK_VL)
    else:
        logger.info(f"跳过DeepSeekVL模型初始化: use_local={deepseek_use_local}, path_valid={bool(deepseek_model_path and os.path.exists(deepseek_model_path) if deepseek_model_path else False)}")
    
    # ERNIEVL - 只有启用本地模型且路径有效时才初始化
    ernie_use_local = os.getenv('ERNIE_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
    ernie_model_path = os.getenv('ERNIE_MODEL_PATH')
    if ernie_use_local and ernie_model_path and os.path.exists(ernie_model_path):
        models_to_init.append(ModelType.ERNIE_VL)
    else:
        logger.info(f"跳过ERNIEVL模型初始化: use_local={ernie_use_local}, path_valid={bool(ernie_model_path and os.path.exists(ernie_model_path) if ernie_model_path else False)}")
    
    initialized_count = 0
    for model_type in models_to_init:
        model_config = get_model_config(model_type)
        logger.info(f"开始初始化模型: {model_type.value}")
        logger.info(f"配置: {model_config}")
        
        if _model_manager.initialize_model(model_type, model_config):
            initialized_count += 1
            logger.info(f"模型 {model_type.value} 初始化成功")
        else:
            logger.warning(f"模型 {model_type.value} 初始化失败")
    
    logger.info(f"模型初始化完成: {initialized_count}/{len(models_to_init)} 个模型初始化成功")
    return _model_manager

def recognize_image_with_model(image: Union[str, bytes, Image.Image],
                              model_type: str = None,
                              task_type: str = 'disease', **kwargs) -> Dict[str, Any]:
    """使用指定模型识别图像的便捷函数"""
    manager = get_model_manager()
    
    # 转换模型类型字符串为枚举
    if model_type:
        try:
            model_enum = ModelType(model_type.lower())
        except ValueError:
            logger.error(f"不支持的模型类型: {model_type}")
            model_enum = None
    else:
        model_enum = None
    
    # 尝试使用指定模型识别
    result = manager.recognize_image(image, model_enum, task_type, **kwargs)
    
    # 如果模型识别失败，使用模拟服务
    if not result.get('success', False):
        logger.error(f"模型 {model_type} 识别失败，错误信息: {result.get('error', '未知错误')}")
        logger.error(f"错误代码: {result.get('error_code', 'UNKNOWN')}")
        logger.warning(f"模型 {model_type} 识别失败，使用模拟识别服务")
        try:
            from utils.mock_recognition import mock_recognize_image
            mock_result = mock_recognize_image(image, task_type, **kwargs)
            # 添加原始模型信息
            mock_result['original_model'] = model_type
            mock_result['fallback_used'] = True
            return mock_result
        except Exception as e:
            logger.error(f"模拟识别服务也失败: {e}")
            # 返回原始错误
            return result
    
    return result

def get_available_models_info() -> List[Dict[str, Any]]:
    """获取所有可用模型信息的便捷函数"""
    manager = get_model_manager()
    return manager.get_available_models()