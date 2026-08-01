"""
图片预处理工具类
用于农业病虫害图像识别的预处理操作
"""

import os
import logging
import numpy as np
from PIL import Image, ImageEnhance, ImageFilter
from io import BytesIO
from typing import Union, Tuple, Optional, Dict, Any
import cv2

logger = logging.getLogger(__name__)

class ImagePreprocessor:
    """图片预处理器"""
    
    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """
        初始化图片预处理器
        
        Args:
            config: 配置参数
        """
        self.config = config or {}
        self.max_size = self.config.get('max_size', 1024)
        self.min_size = self.config.get('min_size', 224)
        self.supported_formats = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff'}
        
        # 图像增强参数
        self.enhance_config = {
            'contrast_factor': self.config.get('contrast_factor', 1.2),
            'brightness_factor': self.config.get('brightness_factor', 1.1),
            'sharpness_factor': self.config.get('sharpness_factor', 1.1),
            'color_factor': self.config.get('color_factor', 1.1)
        }
        
        # 降噪参数
        self.denoise_config = {
            'gaussian_blur_kernel': self.config.get('gaussian_blur_kernel', 3),
            'median_blur_kernel': self.config.get('median_blur_kernel', 3),
            'bilateral_filter_params': {
                'd': self.config.get('bilateral_d', 9),
                'sigma_color': self.config.get('bilateral_sigma_color', 75),
                'sigma_space': self.config.get('bilateral_sigma_space', 75)
            }
        }
    
    def load_image(self, image_source: Union[str, bytes, Image.Image]) -> Image.Image:
        """
        加载图片
        
        Args:
            image_source: 图片来源（文件路径、字节数据或PIL对象）
            
        Returns:
            PIL图片对象
        """
        try:
            if isinstance(image_source, str):
                # 从文件路径加载
                if not os.path.exists(image_source):
                    raise ValueError(f"文件不存在: {image_source}")
                img = Image.open(image_source)
                logger.info(f"从文件路径加载图片: {image_source}")
                
            elif isinstance(image_source, bytes):
                # 从字节数据加载
                img = Image.open(BytesIO(image_source))
                logger.info("从字节数据加载图片")
                
            elif isinstance(image_source, Image.Image):
                # 已是PIL对象
                img = image_source
                logger.info("使用现有PIL图片对象")
                
            else:
                raise ValueError(f"不支持的图片源类型: {type(image_source)}")
            
            return img
            
        except Exception as e:
            logger.error(f"图片加载失败: {e}")
            raise
    
    def validate_image(self, img: Image.Image) -> bool:
        """
        验证图片
        
        Args:
            img: PIL图片对象
            
        Returns:
            是否有效
        """
        try:
            # 检查图片模式
            if img.mode not in ['RGB', 'RGBA', 'L']:
                logger.warning(f"图片模式不支持: {img.mode}，尝试转换为RGB")
                return False
            
            # 检查图片尺寸
            if img.size[0] < 10 or img.size[1] < 10:
                logger.warning(f"图片尺寸过小: {img.size}")
                return False
            
            # 检查图片是否损坏
            img.verify()
            return True
            
        except Exception as e:
            logger.error(f"图片验证失败: {e}")
            return False
    
    def convert_to_rgb(self, img: Image.Image) -> Image.Image:
        """
        转换为RGB模式
        
        Args:
            img: PIL图片对象
            
        Returns:
            RGB模式图片
        """
        try:
            if img.mode != 'RGB':
                logger.info(f"转换图片模式: {img.mode} -> RGB")
                if img.mode == 'RGBA':
                    # RGBA转RGB，使用白色背景
                    background = Image.new('RGB', img.size, (255, 255, 255))
                    background.paste(img, mask=img.split()[3])
                    img = background
                elif img.mode == 'L':
                    # 灰度图转RGB
                    img = img.convert('RGB')
                else:
                    # 其他模式转RGB
                    img = img.convert('RGB')
            
            return img
            
        except Exception as e:
            logger.error(f"图片模式转换失败: {e}")
            raise
    
    def resize_image(self, img: Image.Image, 
                    size: Optional[Tuple[int, int]] = None,
                    keep_aspect_ratio: bool = True,
                    resample: int = Image.Resampling.LANCZOS) -> Image.Image:
        """
        调整图片大小
        
        Args:
            img: PIL图片对象
            size: 目标尺寸（宽度, 高度）
            keep_aspect_ratio: 是否保持宽高比
            resample: 重采样方法
            
        Returns:
            调整后的图片
        """
        try:
            original_size = img.size
            logger.info(f"调整图片大小: {original_size}")
            
            if size is None:
                # 自动调整大小
                max_dimension = max(original_size)
                if max_dimension > self.max_size:
                    ratio = self.max_size / max_dimension
                    new_size = (int(original_size[0] * ratio), int(original_size[1] * ratio))
                    img = img.resize(new_size, resample)
                    logger.info(f"图片大小调整为: {new_size}")
            else:
                # 指定尺寸调整
                if keep_aspect_ratio:
                    img.thumbnail(size, resample)
                    logger.info(f"保持宽高比调整图片大小: {img.size}")
                else:
                    img = img.resize(size, resample)
                    logger.info(f"强制调整图片大小: {size}")
            
            return img
            
        except Exception as e:
            logger.error(f"图片大小调整失败: {e}")
            raise
    
    def enhance_image(self, img: Image.Image, 
                     enhance_config: Optional[Dict[str, float]] = None) -> Image.Image:
        """
        增强图片质量
        
        Args:
            img: PIL图片对象
            enhance_config: 增强配置
            
        Returns:
            增强后的图片
        """
        try:
            config = enhance_config or self.enhance_config
            logger.info("开始图片增强处理")
            
            # 对比度增强
            if config.get('contrast_factor', 1.0) != 1.0:
                enhancer = ImageEnhance.Contrast(img)
                img = enhancer.enhance(config['contrast_factor'])
                logger.info(f"对比度增强: {config['contrast_factor']}")
            
            # 亮度增强
            if config.get('brightness_factor', 1.0) != 1.0:
                enhancer = ImageEnhance.Brightness(img)
                img = enhancer.enhance(config['brightness_factor'])
                logger.info(f"亮度增强: {config['brightness_factor']}")
            
            # 锐度增强
            if config.get('sharpness_factor', 1.0) != 1.0:
                enhancer = ImageEnhance.Sharpness(img)
                img = enhancer.enhance(config['sharpness_factor'])
                logger.info(f"锐度增强: {config['sharpness_factor']}")
            
            # 色彩增强
            if config.get('color_factor', 1.0) != 1.0:
                enhancer = ImageEnhance.Color(img)
                img = enhancer.enhance(config['color_factor'])
                logger.info(f"色彩增强: {config['color_factor']}")
            
            return img
            
        except Exception as e:
            logger.error(f"图片增强失败: {e}")
            # 返回原图
            return img
    
    def denoise_image(self, img: Image.Image, 
                    denoise_config: Optional[Dict[str, Any]] = None) -> Image.Image:
        """
        图片降噪
        
        Args:
            img: PIL图片对象
            denoise_config: 降噪配置
            
        Returns:
            降噪后的图片
        """
        try:
            config = denoise_config or self.denoise_config
            logger.info("开始图片降噪处理")
            
            # 转换为OpenCV格式
            img_cv = np.array(img)
            img_cv = cv2.cvtColor(img_cv, cv2.COLOR_RGB2BGR)
            
            # 高斯模糊
            if config.get('gaussian_blur_kernel', 0) > 0:
                kernel_size = config['gaussian_blur_kernel']
                if kernel_size % 2 == 1:  # 必须是奇数
                    img_cv = cv2.GaussianBlur(img_cv, (kernel_size, kernel_size), 0)
                    logger.info(f"应用高斯模糊: kernel={kernel_size}")
            
            # 中值滤波
            if config.get('median_blur_kernel', 0) > 0:
                kernel_size = config['median_blur_kernel']
                if kernel_size % 2 == 1:  # 必须是奇数
                    img_cv = cv2.medianBlur(img_cv, kernel_size)
                    logger.info(f"应用中值滤波: kernel={kernel_size}")
            
            # 双边滤波
            bilateral_params = config.get('bilateral_filter_params', {})
            if bilateral_params:
                d = bilateral_params.get('d', 9)
                sigma_color = bilateral_params.get('sigma_color', 75)
                sigma_space = bilateral_params.get('sigma_space', 75)
                img_cv = cv2.bilateralFilter(img_cv, d, sigma_color, sigma_space)
                logger.info(f"应用双边滤波: d={d}, sigma_color={sigma_color}, sigma_space={sigma_space}")
            
            # 转换回PIL格式
            img_cv = cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB)
            img_denoised = Image.fromarray(img_cv)
            
            return img_denoised
            
        except Exception as e:
            logger.error(f"图片降噪失败: {e}")
            # 返回原图
            return img
    
    def normalize_image(self, img: Image.Image) -> Image.Image:
        """
        图片标准化
        
        Args:
            img: PIL图片对象
            
        Returns:
            标准化后的图片
        """
        try:
            logger.info("开始图片标准化处理")
            
            # 转换为numpy数组
            img_array = np.array(img)
            
            # 归一化到0-255范围
            img_array = img_array.astype(np.float32)
            img_array = (img_array - img_array.min()) / (img_array.max() - img_array.min()) * 255
            img_array = img_array.astype(np.uint8)
            
            # 转换回PIL格式
            img_normalized = Image.fromarray(img_array)
            
            return img_normalized
            
        except Exception as e:
            logger.error(f"图片标准化失败: {e}")
            # 返回原图
            return img
    
    def apply_crop(self, img: Image.Image, 
                  crop_box: Optional[Tuple[int, int, int, int]] = None,
                  center_crop: bool = False) -> Image.Image:
        """
        裁剪图片
        
        Args:
            img: PIL图片对象
            crop_box: 裁剪区域 (left, top, right, bottom)
            center_crop: 是否中心裁剪
            
        Returns:
            裁剪后的图片
        """
        try:
            if center_crop:
                # 中心裁剪为正方形
                width, height = img.size
                size = min(width, height)
                left = (width - size) // 2
                top = (height - size) // 2
                right = left + size
                bottom = top + size
                crop_box = (left, top, right, bottom)
                logger.info(f"中心裁剪: {crop_box}")
            
            if crop_box:
                img = img.crop(crop_box)
                logger.info(f"图片裁剪: {crop_box}")
            
            return img
            
        except Exception as e:
            logger.error(f"图片裁剪失败: {e}")
            # 返回原图
            return img
    
    def preprocess_for_model(self, image_source: Union[str, bytes, Image.Image],
                            config: Optional[Dict[str, Any]] = None) -> Image.Image:
        """
        为模型预处理图片（完整流程）
        
        Args:
            image_source: 图片来源
            config: 预处理配置
            
        Returns:
            预处理后的图片
        """
        try:
            config = config or {}
            logger.info("开始图片预处理完整流程")
            
            # 1. 加载图片
            img = self.load_image(image_source)
            
            # 2. 验证图片
            if not self.validate_image(img):
                raise ValueError("图片验证失败")
            
            # 3. 转换为RGB模式
            img = self.convert_to_rgb(img)
            
            # 4. 调整大小
            if not config.get('skip_resize', False):
                img = self.resize_image(img)
            
            # 5. 图片增强
            if config.get('enhance', True):
                img = self.enhance_image(img, config.get('enhance_config'))
            
            # 6. 图片降噪
            if config.get('denoise', False):
                img = self.denoise_image(img, config.get('denoise_config'))
            
            # 7. 标准化
            if config.get('normalize', True):
                img = self.normalize_image(img)
            
            # 8. 裁剪
            if config.get('center_crop', False):
                img = self.apply_crop(img, center_crop=True)
            elif 'crop_box' in config:
                img = self.apply_crop(img, config['crop_box'])
            
            logger.info("图片预处理完成")
            return img
            
        except Exception as e:
            logger.error(f"图片预处理失败: {e}")
            raise
    
    def get_image_info(self, image_source: Union[str, bytes, Image.Image]) -> Dict[str, Any]:
        """
        获取图片信息
        
        Args:
            image_source: 图片来源
            
        Returns:
            图片信息字典
        """
        try:
            img = self.load_image(image_source)
            
            info = {
                'size': img.size,
                'mode': img.mode,
                'format': img.format,
                'width': img.width,
                'height': img.height,
                'aspect_ratio': img.width / img.height,
                'has_transparency': img.mode in ['RGBA', 'LA'] or 'transparency' in img.info
            }
            
            return info
            
        except Exception as e:
            logger.error(f"获取图片信息失败: {e}")
            return {'error': str(e)}


# 便捷函数
def preprocess_image(image_source: Union[str, bytes, Image.Image],
                    config: Optional[Dict[str, Any]] = None) -> Image.Image:
    """
    便捷的图片预处理函数
    
    Args:
        image_source: 图片来源
        config: 预处理配置
        
    Returns:
        预处理后的图片
    """
    preprocessor = ImagePreprocessor(config)
    return preprocessor.preprocess_for_model(image_source, config)


def get_image_info(image_source: Union[str, bytes, Image.Image]) -> Dict[str, Any]:
    """
    便捷的获取图片信息函数
    
    Args:
        image_source: 图片来源
        
    Returns:
        图片信息字典
    """
    preprocessor = ImagePreprocessor()
    return preprocessor.get_image_info(image_source)