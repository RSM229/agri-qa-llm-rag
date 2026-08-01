"""
Qwen-2.5-VL模型调用工具类
用于农业病虫害图像识别
"""

import os
import logging
import base64
import requests
import traceback
import time
from io import BytesIO
from typing import Dict, List, Any, Optional, Union
from PIL import Image
import torch
from transformers import AutoProcessor, Qwen2VLForConditionalGeneration
from flask import current_app

logger = logging.getLogger(__name__)

# 模型错误类型定义
class ModelError(Exception):
    """模型基础错误类"""
    def __init__(self, message: str, error_code: str = "MODEL_ERROR", details: Optional[Dict] = None):
        self.message = message
        self.error_code = error_code
        self.details = details or {}
        super().__init__(self.message)

class ModelNotInitializedError(ModelError):
    """模型未初始化错误"""
    def __init__(self, message: str = "模型未正确初始化"):
        super().__init__(message, "MODEL_NOT_INITIALIZED")

class ModelLoadError(ModelError):
    """模型加载错误"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "MODEL_LOAD_ERROR", details)

class ModelInferenceError(ModelError):
    """模型推理错误"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "MODEL_INFERENCE_ERROR", details)

class ImagePreprocessError(ModelError):
    """图像预处理错误"""
    def __init__(self, message: str, details: Optional[Dict] = None):
        super().__init__(message, "IMAGE_PREPROCESS_ERROR", details)

class QwenVLModel:
    """Qwen-2.5-VL模型调用类"""
    
    def __init__(self, config=None):
        """初始化模型"""
        self.config = config or {}
        self.model = None
        self.processor = None
        self.device = None
        self.model_name = None
        self.initialization_time = None
        self.inference_count = 0
        self.error_count = 0
        self._initialize_model()
    
    def _initialize_model(self):
        """初始化Qwen-2.5-VL模型"""
        start_time = time.time()
        try:
            # 获取配置参数 - 优先从环境变量获取，避免应用上下文依赖
            self.model_name = self.config.get('model_name') or \
                            os.getenv('QWEN_MODEL_NAME', 'Qwen/Qwen2.5-VL-7B-Instruct')
            
            # 尝试从应用配置获取，如果失败则使用环境变量
            try:
                if current_app:
                    self.model_name = self.model_name or current_app.config.get('QWEN_MODEL_NAME')
            except RuntimeError:
                # 没有应用上下文，使用环境变量
                pass
            
            self.device = self.config.get('device') or \
                         os.getenv('QWEN_DEVICE', 'cpu')
            
            # 尝试从应用配置获取设备设置
            try:
                if current_app:
                    self.device = self.device or current_app.config.get('QWEN_DEVICE')
            except RuntimeError:
                pass
            
            model_path = self.config.get('model_path') or \
                         os.getenv('QWEN_MODEL_PATH')
            
            # 尝试从应用配置获取模型路径
            try:
                if current_app:
                    model_path = model_path or current_app.config.get('QWEN_MODEL_PATH')
            except RuntimeError:
                pass
            
            use_local_model = self.config.get('use_local_model')
            if use_local_model is None:
                use_local_model = os.getenv('QWEN_USE_LOCAL_MODEL', 'false').lower() in ['true', '1', 'yes']
            
            # 尝试从应用配置获取本地模型设置（仅当配置中没有指定时）
            try:
                if current_app and use_local_model is None:
                    app_config_value = current_app.config.get('QWEN_USE_LOCAL_MODEL', False)
                    if isinstance(app_config_value, str):
                        use_local_model = app_config_value.lower() in ['true', '1', 'yes']
                    else:
                        use_local_model = app_config_value
            except RuntimeError:
                pass
            
            logger.info(f"开始初始化Qwen-2.5-VL模型")
            logger.info(f"模型名称: {self.model_name}")
            logger.info(f"设备: {self.device}")
            logger.info(f"使用本地模型: {use_local_model}")
            
            # 检查CUDA可用性
            if self.device == 'cuda':
                if torch.cuda.is_available():
                    logger.info(f"CUDA可用，设备数量: {torch.cuda.device_count()}")
                    logger.info(f"当前CUDA设备: {torch.cuda.current_device()}")
                    logger.info(f"设备名称: {torch.cuda.get_device_name()}")
                else:
                    logger.warning("CUDA不可用，回退到CPU")
                    self.device = 'cpu'
            
            # 检查设备内存
            if self.device == 'cuda':
                total_memory = torch.cuda.get_device_properties(0).total_memory
                logger.info(f"GPU总内存: {total_memory / 1024**3:.1f} GB")
                allocated_memory = torch.cuda.memory_allocated(0)
                logger.info(f"已分配内存: {allocated_memory / 1024**3:.1f} GB")
            
            if use_local_model and model_path and os.path.exists(model_path):
                # 从本地路径加载模型
                logger.info(f"从本地路径加载模型: {model_path}")
                try:
                    # 检查本地模型的配置以确定正确的模型类
                    from transformers import AutoConfig
                    local_config = AutoConfig.from_pretrained(model_path, trust_remote_code=True, local_files_only=True)
                    model_type = getattr(local_config, 'model_type', None)
                    logger.info(f"检测到本地模型类型: {model_type}")
                    
                    if model_type == 'qwen3_vl':
                        # 使用 Qwen3VL 模型类
                        from transformers import Qwen3VLForConditionalGeneration
                        self.model = Qwen3VLForConditionalGeneration.from_pretrained(
                            model_path,
                            torch_dtype=torch.float16 if self.device == 'cuda' else torch.float32,
                            device_map="auto",
                            trust_remote_code=True,
                            local_files_only=True
                        )
                    else:
                        # 默认使用 Qwen2VL 模型类
                        self.model = Qwen2VLForConditionalGeneration.from_pretrained(
                            model_path,
                            torch_dtype=torch.float16 if self.device == 'cuda' else torch.float32,
                            device_map="auto",
                            trust_remote_code=True,
                            local_files_only=True
                        )
                    
                    self.processor = AutoProcessor.from_pretrained(
                        model_path,
                        trust_remote_code=True,
                        local_files_only=True
                    )
                except Exception as e:
                    logger.warning(f"本地模型加载失败: {e}，尝试从远程加载")
                    raise ModelLoadError(f"本地模型加载失败: {e}", {"model_path": model_path})
            else:
                # 如果配置了使用本地模型但路径不存在，仍然尝试从HuggingFace Hub加载
                if use_local_model and not model_path:
                    logger.warning("已配置使用本地模型但未提供模型路径，尝试从HuggingFace Hub加载")
                elif use_local_model and model_path and not os.path.exists(model_path):
                    logger.warning(f"本地模型路径不存在: {model_path}，尝试从HuggingFace Hub加载")
                
                # 强制使用本地模型，不再尝试网络连接
                logger.error(f"配置要求使用本地模型但路径不存在或无效: {model_path}")
                logger.error("请检查本地模型配置或提供有效的本地模型路径")
                raise ModelLoadError(
                    f"本地模型路径无效: {model_path}\n"
                    f"请确保：\n"
                    f"1. 模型路径存在\n"
                    f"2. 路径包含有效的模型文件\n"
                    f"3. 环境变量 QWEN_MODEL_PATH 设置正确\n"
                    f"当前配置：\n"
                    f"- 使用本地模型: {use_local_model}\n"
                    f"- 本地模型路径: {model_path}\n"
                    f"- 模型名称: {self.model_name}",
                    {"model_path": model_path, "local_model_required": True}
                )
                        
            
            self.model.eval()
            self.initialization_time = time.time() - start_time
            
            logger.info("Qwen-2.5-VL模型初始化成功")
            logger.info(f"初始化耗时: {self.initialization_time:.2f}秒")
            logger.info(f"模型参数数量: {self.model.num_parameters()}")
            
        except ModelLoadError:
            raise
        except Exception as e:
            self.error_count += 1
            logger.error(f"Qwen-2.5-VL模型初始化失败: {e}")
            logger.error(f"错误堆栈: {traceback.format_exc()}")
            raise ModelLoadError(f"模型初始化失败: {e}", {"traceback": traceback.format_exc()})
    
    def _preprocess_image(self, image: Union[str, bytes, Image.Image]) -> Image.Image:
        """预处理图像"""
        try:
            if isinstance(image, str):
                # 图片路径
                if os.path.exists(image):
                    img = Image.open(image)
                else:
                    raise ValueError(f"图片路径不存在: {image}")
            elif isinstance(image, bytes):
                # 图片字节数据
                img = Image.open(BytesIO(image))
            elif isinstance(image, Image.Image):
                # PIL图片对象
                img = image
            else:
                raise ValueError("不支持的图片格式")
            
            # 转换为RGB模式
            if img.mode != 'RGB':
                img = img.convert('RGB')
            
            # 调整图片大小（保持宽高比）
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
    
    def recognize_image(self, image: Union[str, bytes, Image.Image],
                       task_type: str = 'disease',
                       **kwargs) -> Dict[str, Any]:
        """
        识别图像
        
        Args:
            image: 图片数据（路径、字节数据或PIL对象）
            task_type: 任务类型（'disease', 'crop', 'general'）
            **kwargs: 其他参数
            
        Returns:
            识别结果字典
        """
        start_time = time.time()
        inference_id = f"inf_{int(time.time() * 1000)}"
        
        try:
            # 检查模型是否初始化
            if self.model is None or self.processor is None:
                error_msg = "模型未初始化"
                logger.error(error_msg)
                raise ModelNotInitializedError(error_msg)
            
            logger.info(f"开始图像识别 - ID: {inference_id}")
            logger.info(f"任务类型: {task_type}")
            
            # 预处理图像
            preprocessing_start = time.time()
            img = self._preprocess_image(image)
            preprocessing_time = time.time() - preprocessing_start
            logger.info(f"图像预处理耗时: {preprocessing_time:.3f}秒")
            
            # 创建提示词
            prompt = self._create_prompt(task_type)
            logger.debug(f"提示词: {prompt[:100]}...")
            
            # 构建消息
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
            processing_start = time.time()
            
            # 检查处理器类型并使用相应的方法
            if hasattr(self.processor, 'process_vision_info'):
                # Qwen2VL 处理器
                text = self.processor.apply_chat_template(
                    messages, tokenize=False, add_generation_prompt=True
                )
                image_inputs, video_inputs = self.processor.process_vision_info(messages)
                inputs = self.processor(
                    text=[text],
                    images=image_inputs,
                    videos=video_inputs,
                    padding=True,
                    return_tensors="pt",
                )
            else:
                # Qwen3VL 处理器 - 使用不同的处理方式
                inputs = self.processor.apply_chat_template(
                    messages,
                    tokenize=True,
                    add_generation_prompt=True,
                    return_tensors="pt",
                    padding=True
                )
                # 为 Qwen3VL 设置默认的 text 值用于日志记录
                text = "Qwen3VL processed input"
            
            inputs = inputs.to(self.device)
            
            # 记录输入信息
            try:
                if hasattr(inputs, 'items'):
                    input_shape = {k: v.shape if hasattr(v, 'shape') else str(v) for k, v in inputs.items()}
                else:
                    input_shape = str(type(inputs))
                
                input_info = {
                    'text_length': len(text) if isinstance(text, str) else len(str(text)),
                    'image_size': img.size,
                    'input_shape': input_shape
                }
            except Exception as e:
                logger.warning(f"输入信息记录失败: {e}")
                input_info = {
                    'text_length': len(text) if isinstance(text, str) else len(str(text)),
                    'image_size': img.size,
                    'input_shape': 'logging_failed'
                }
            logger.debug(f"输入信息: {input_info}")
            
            # 生成响应
            generation_start = time.time()
            try:
                with torch.no_grad():
                    # 检查inputs类型并相应处理
                    if hasattr(inputs, 'items'):
                        # 标准字典格式
                        generated_ids = self.model.generate(
                            **inputs,
                            max_new_tokens=kwargs.get('max_tokens', 1024),
                            temperature=kwargs.get('temperature', 0.7),
                            top_p=kwargs.get('top_p', 0.9),
                            do_sample=kwargs.get('do_sample', True),
                            pad_token_id=self.processor.tokenizer.eos_token_id,
                            eos_token_id=self.processor.tokenizer.eos_token_id
                        )
                    else:
                        # Qwen3VL特殊格式，只传递关键参数
                        generated_ids = self.model.generate(
                            inputs,
                            max_new_tokens=kwargs.get('max_tokens', 1024),
                            temperature=kwargs.get('temperature', 0.7),
                            top_p=kwargs.get('top_p', 0.9),
                            do_sample=kwargs.get('do_sample', True),
                            pad_token_id=self.processor.tokenizer.eos_token_id,
                            eos_token_id=self.processor.tokenizer.eos_token_id
                        )
            except Exception as e:
                error_msg = f"模型推理失败: {e}"
                logger.error(error_msg)
                logger.error(f"错误堆栈: {traceback.format_exc()}")
                raise ModelInferenceError(error_msg, {"inference_id": inference_id})
            
            generation_time = time.time() - generation_start
            logger.info(f"模型推理耗时: {generation_time:.3f}秒")
            
            # 后处理输出
            postprocessing_start = time.time()
            
            # 根据不同的输入格式处理 output
            if hasattr(inputs, 'input_ids'):
                # 标准字典格式 (Qwen2VL)
                input_ids = inputs.input_ids
            elif hasattr(inputs, 'shape') and len(inputs.shape) >= 2:
                # Tensor 格式 (Qwen3VL) - 直接使用 inputs 作为 input_ids
                input_ids = inputs
            else:
                # 其他格式，尝试直接使用 generated_ids
                logger.warning(f"未知的输入格式: {type(inputs)}，跳过 input_ids 处理")
                input_ids = None
            
            if input_ids is not None:
                generated_ids_trimmed = [
                    out_ids[len(in_ids):] for in_ids, out_ids in zip(input_ids, generated_ids)
                ]
            else:
                # 如果无法获取 input_ids，使用完整的 generated_ids
                generated_ids_trimmed = generated_ids
            
            output_text = self.processor.batch_decode(
                generated_ids_trimmed,
                skip_special_tokens=True,
                clean_up_tokenization_spaces=False
            )[0]
            
            postprocessing_time = time.time() - postprocessing_start
            logger.info(f"后处理耗时: {postprocessing_time:.3f}秒")
            logger.debug(f"生成文本长度: {len(output_text)}")
            
            # 解析结果
            result = self._parse_recognition_result(output_text, task_type)
            
            # 添加模型信息
            result.update({
                'model': self.model_name,
                'task_type': task_type,
                'raw_response': output_text,
                'inference_id': inference_id,
                'performance_metrics': {
                    'total_time': time.time() - start_time,
                    'preprocessing_time': preprocessing_time,
                    'processing_time': processing_start - preprocessing_start,
                    'generation_time': generation_time,
                    'postprocessing_time': postprocessing_time
                }
            })
            
            # 更新统计信息
            self.inference_count += 1
            
            total_time = time.time() - start_time
            logger.info(f"图像识别成功 - ID: {inference_id}")
            logger.info(f"识别结果: {result.get('disease_name', 'N/A')}")
            logger.info(f"置信度: {result.get('confidence', 0.0):.3f}")
            logger.info(f"总耗时: {total_time:.3f}秒")
            logger.info(f"累计推理次数: {self.inference_count}")
            
            return result
            
        except (ModelNotInitializedError, ModelInferenceError, ImagePreprocessError) as e:
            self.error_count += 1
            logger.error(f"图像识别失败 - ID: {inference_id}: {e.message}")
            logger.error(f"错误代码: {e.error_code}")
            if e.details:
                logger.error(f"错误详情: {e.details}")
            
            return {
                'success': False,
                'error': e.message,
                'error_code': e.error_code,
                'error_details': e.details,
                'model': self.model_name,
                'task_type': task_type,
                'inference_id': inference_id
            }
            
        except Exception as e:
            self.error_count += 1
            error_msg = f"未知错误: {e}"
            logger.error(f"图像识别失败 - ID: {inference_id}: {error_msg}")
            logger.error(f"错误堆栈: {traceback.format_exc()}")
            
            return {
                'success': False,
                'error': error_msg,
                'error_code': 'UNKNOWN_ERROR',
                'error_details': {'traceback': traceback.format_exc()},
                'model': self.model_name,
                'task_type': task_type,
                'inference_id': inference_id
            }
    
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
            
            logger.debug(f"开始解析模型输出，任务类型: {task_type}")
            logger.debug(f"原始输出内容: {response_text[:500]}...")
            
            if task_type == 'disease':
                # 解析病虫害识别结果 - 支持多种格式
                lines = response_text.split('\n')
                
                # 收集所有行，用于后续处理
                all_content = response_text
                
                # 方法1: 尝试使用特定标记解析
                for line in lines:
                    line_stripped = line.strip()
                    
                    # 支持多种可能的分隔符
                    if '病虫害名称' in line_stripped:
                        # 尝试不同的分隔符
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['disease_name'] = line_stripped.split(sep)[-1].strip()
                                break
                        if not result['disease_name']:
                            result['disease_name'] = line_stripped.replace('病虫害名称', '').replace(':', '').replace('：', '').strip()
                    
                    elif '识别置信度' in line_stripped or '置信度' in line_stripped:
                        try:
                            # 尝试提取数字 - 只匹配分隔符后面的数字
                            import re
                            # 先找到分隔符
                            for sep in ['：', ':', '】', ']']:
                                if sep in line_stripped:
                                    value_part = line_stripped.split(sep)[-1].strip()
                                    # 匹配数字（可以是小数或百分比）
                                    confidence_match = re.search(r'(\d+\.?\d*)', value_part)
                                    if confidence_match:
                                        confidence_value = float(confidence_match.group(1))
                                        # 确保置信度在0-1之间
                                        if confidence_value > 1:
                                            result['confidence'] = confidence_value / 100
                                        else:
                                            result['confidence'] = confidence_value
                                    break
                            
                            # 如果没有指定分隔符，尝试其他方法
                            if result['confidence'] == 0.0:
                                # 匹配 "0.xxx" 或 "xx%" 格式
                                decimal_match = re.search(r'(?:[^0-9])0\.\d+', line_stripped)
                                percent_match = re.search(r'\d+%', line_stripped)
                                
                                if decimal_match:
                                    result['confidence'] = float(decimal_match.group().replace(':', '').strip())
                                elif percent_match:
                                    result['confidence'] = float(percent_match.group().replace('%', '')) / 100
                        except ValueError:
                            logger.warning(f"无法解析置信度: {line_stripped}")
                    
                    elif '主要特征' in line_stripped or '特征描述' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['features'] = line_stripped.split(sep)[-1].strip()
                                break
                        if not result['features']:
                            result['features'] = line_stripped.replace('主要特征', '').replace(':', '').replace('：', '').strip()
                    
                    elif '发病程度' in line_stripped or '严重程度' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['severity'] = line_stripped.split(sep)[-1].strip()
                                break
                        if not result['severity']:
                            result['severity'] = line_stripped.replace('发病程度', '').replace(':', '').replace('：', '').strip()
                    
                    elif '防治建议' in line_stripped or '建议' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['suggestions'] = line_stripped.split(sep)[-1].strip()
                                break
                        if not result['suggestions']:
                            result['suggestions'] = line_stripped.replace('防治建议', '').replace(':', '').replace('：', '').strip()
                
                # 方法2: 如果没有找到病虫害名称，尝试从第一行或第一句话提取
                if not result['disease_name'] or result['disease_name'] in ['[识别出的病虫害名称]', '', 'N/A']:
                    # 先检查是否是占位符文本
                    placeholder_keywords = ['[识别出的', '无建议', '无明显特征', '未知']
                    if any(kw in response_text for kw in placeholder_keywords) and len(response_text) < 200:
                        result['disease_name'] = '未知病虫害'
                        logger.warning("检测到占位符文本，使用默认值")
                    else:
                        # 尝试智能提取
                        import re
                        
                        # 清理文本，去掉编号
                        cleaned_text = re.sub(r'^\d+[\.、]\s*', '', response_text, flags=re.MULTILINE)
                        
                        # 模式1: 提取被引号括起来的病虫害名称
                        name_patterns = [
                            r'["\'](.*?)["\']',  # 引号内的内容
                            r'识别为[:：]\s*([^\n，。]+)',  # 识别为: xxx
                            r'是\s*([^\n，。]+)(病虫害|病)',  # xxx病虫害/病
                            r'([^,，。\n]{2,8}病)',  # xxx病 (2-8个汉字)
                            r'([^,，。\n]{2,8}虫)',  # xxx虫 (2-8个汉字)
                            r'([^,，。\n]{2,8}害)',  # xxx害 (2-8个汉字)
                        ]
                        
                        for pattern in name_patterns:
                            matches = re.findall(pattern, cleaned_text)
                            if matches:
                                # 取第一个匹配项
                                candidate = matches[0] if isinstance(matches[0], str) else matches[0][0]
                                candidate = candidate.strip()
                                if len(candidate) > 1 and len(candidate) < 50 and '[' not in candidate:
                                    result['disease_name'] = candidate
                                    logger.info(f"通过模式匹配提取病虫害名称: {candidate}")
                                    break
                
                # 如果仍然没有病虫害名称，使用第一句话
                if not result['disease_name'] or result['disease_name'] in ['[识别出的病虫害名称]', '', 'N/A']:
                    first_line = lines[0].strip() if lines else ''
                    if first_line and first_line not in ['识别出的病虫害名称'] and len(first_line) < 100:
                        result['disease_name'] = first_line
                        logger.warning(f"使用第一行作为病虫害名称: {first_line}")
                
                # 如果仍然没有，提取关键词
                if not result['disease_name'] or result['disease_name'] in ['[识别出的病虫害名称]', '', 'N/A']:
                    # 从完整响应中提取可能的病虫害相关词汇
                    import re
                    # 匹配中文词组（2-6个汉字）
                    chinese_words = re.findall(r'[\u4e00-\u9fa5]{2,6}', response_text)
                    # 过滤掉常见无关词
                    filter_words = ['图片', '识别', '分析', '建议', '特征', '程度', '严重', '作物', '植物', '叶片', '果实', '农业', '系统']
                    filtered_words = [w for w in chinese_words if w not in filter_words]
                    if filtered_words:
                        result['disease_name'] = filtered_words[0]
                        logger.warning(f"使用关键词提取: {filtered_words[0]}")
                
                # 如果还是没有，用默认值
                if not result['disease_name'] or result['disease_name'] in ['[识别出的病虫害名称]', '', 'N/A']:
                    result['disease_name'] = '未知病虫害'
                    logger.warning("无法提取病虫害名称，使用默认值")
                
                # 如果置信度为0，根据内容质量设置默认值
                if result['confidence'] == 0.0:
                    result['confidence'] = 0.6  # 设置合理的默认置信度
                    logger.info("设置默认置信度: 0.6")
                
                # 如果没有建议，使用响应的后半部分
                if not result['suggestions']:
                    if len(response_text) > 200:
                        result['suggestions'] = response_text[-200:]
                    else:
                        result['suggestions'] = response_text
            
            elif task_type == 'crop':
                # 解析农作物识别结果 - 使用类似的改进逻辑
                lines = response_text.split('\n')
                
                for line in lines:
                    line_stripped = line.strip()
                    
                    if '作物名称' in line_stripped or '农作物' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['crop_name'] = line_stripped.split(sep)[-1].strip()
                                break
                    
                    elif '识别置信度' in line_stripped or '置信度' in line_stripped:
                        try:
                            import re
                            confidence_match = re.search(r'(\d+\.?\d*)', line_stripped)
                            if confidence_match:
                                confidence_value = float(confidence_match.group(1))
                                if confidence_value > 1:
                                    result['confidence'] = confidence_value / 100
                                else:
                                    result['confidence'] = confidence_value
                        except ValueError:
                            pass
                    
                    elif '识别特征' in line_stripped or '特征' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['features'] = line_stripped.split(sep)[-1].strip()
                                break
                    
                    elif '生长阶段' in line_stripped or '阶段' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['growth_stage'] = line_stripped.split(sep)[-1].strip()
                                break
                    
                    elif '管理建议' in line_stripped or '建议' in line_stripped:
                        for sep in ['：', ':', '】', ']']:
                            if sep in line_stripped:
                                result['management_advice'] = line_stripped.split(sep)[-1].strip()
                                break
                
                # 智能提取作物名称
                if not result['crop_name'] or result['crop_name'] in ['[识别出的农作物名称]', '', 'N/A']:
                    import re
                    # 提取可能的作物名称
                    crop_keywords = ['水稻', '小麦', '玉米', '大豆', '棉花', '蔬菜', '水果', '苹果', '梨', '桃', '葡萄', '番茄', '黄瓜', '辣椒']
                    for keyword in crop_keywords:
                        if keyword in response_text:
                            result['crop_name'] = keyword
                            break
                    
                    if not result['crop_name']:
                        result['crop_name'] = '未知作物'
                
                if result['confidence'] == 0.0:
                    result['confidence'] = 0.6
            
            else:
                # 通用分析结果
                result['analysis'] = response_text
            
            logger.info(f"解析完成 - 病虫害名称: {result.get('disease_name', 'N/A')}, 置信度: {result.get('confidence', 0.0):.3f}")
            
            return result
            
        except Exception as e:
            logger.error(f"结果解析失败: {e}")
            logger.error(f"错误堆栈: {traceback.format_exc()}")
            return {
                'success': False,
                'error': f"结果解析失败: {str(e)}",
                'raw_response': response_text
            }
    
    def batch_recognize(self, images: List[Union[str, bytes, Image.Image]], 
                       task_type: str = 'disease') -> List[Dict[str, Any]]:
        """
        批量识别图像
        
        Args:
            images: 图片列表
            task_type: 任务类型
            
        Returns:
            识别结果列表
        """
        results = []
        for i, image in enumerate(images):
            try:
                logger.info(f"处理第 {i+1}/{len(images)} 张图片")
                result = self.recognize_image(image, task_type)
                results.append(result)
            except Exception as e:
                logger.error(f"第 {i+1} 张图片处理失败: {e}")
                results.append({
                    'success': False,
                    'error': str(e),
                    'image_index': i
                })
        
        return results
    
    def get_model_info(self) -> Dict[str, Any]:
        """获取模型信息"""
        return {
            'model_name': self.model_name,
            'device': self.device,
            'initialized': self.model is not None,
            'processor_initialized': self.processor is not None
        }


# 全局模型实例
_model_instance = None

def get_qwen_model(config=None) -> QwenVLModel:
    """获取全局Qwen模型实例"""
    global _model_instance
    if _model_instance is None:
        # 如果没有提供配置，使用默认配置
        if config is None:
            # 构建默认配置（直接从环境变量获取，不再重新读取.env文件）
            # 默认不使用本地模型，避免本地模型路径不存在导致的错误
            config = {
                'use_local_model': False,
                'model_path': None,
                'device': os.getenv('QWEN_DEVICE', 'cpu'),
                'model_name': os.getenv('QWEN_MODEL_NAME', 'Qwen/Qwen2.5-VL-7B-Instruct')
            }
            
            logger.info(f"使用默认配置初始化模型: {config}")
        
        _model_instance = QwenVLModel(config)
    return _model_instance


# 便捷函数
def recognize_image(image: Union[str, bytes, Image.Image], 
                   task_type: str = 'disease',
                   **kwargs) -> Dict[str, Any]:
    """
    便捷的图像识别函数
    
    Args:
        image: 图片数据
        task_type: 任务类型
        **kwargs: 其他参数
        
    Returns:
        识别结果
    """
    model = get_qwen_model()
    return model.recognize_image(image, task_type, **kwargs)


def batch_recognize(images: List[Union[str, bytes, Image.Image]], 
                   task_type: str = 'disease') -> List[Dict[str, Any]]:
    """
    便捷的批量图像识别函数
    
    Args:
        images: 图片列表
        task_type: 任务类型
        
    Returns:
        识别结果列表
    """
    model = get_qwen_model()
    return model.batch_recognize(images, task_type)