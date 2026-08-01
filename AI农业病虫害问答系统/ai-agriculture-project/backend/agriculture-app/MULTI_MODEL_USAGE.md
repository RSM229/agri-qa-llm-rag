# 多模型视觉语言系统使用指南

## 概述

本系统集成了多种视觉语言模型，支持农业病虫害图像识别、农作物识别等功能。

### 支持的模型

1. **Qwen2.5-VL** - 阿里通义千问2.5代视觉语言模型
2. **Qwen3-VL** - 阿里通义千问3代视觉语言模型  
3. **Deepseek-VL** - DeepSeek视觉语言模型（1.3B参数，4bit量化）
4. **ERNIE-VL** - 百度文心视觉语言模型

## 安装和配置

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 环境变量配置

创建 `.env` 文件并配置以下变量：

```bash
# 基础配置
DEFAULT_VL_MODEL=qwen_vl
ENABLE_MULTI_MODEL=true
AUTO_LOAD_MODELS=true

# Qwen2.5-VL配置
QWEN_MODEL_NAME=Qwen/Qwen2.5-VL-7B-Instruct
QWEN_DEVICE=cuda
QWEN_USE_LOCAL_MODEL=false

# Qwen3-VL配置
QWEN3_MODEL_NAME=Qwen/Qwen-VL-Chat
QWEN3_DEVICE=cuda

# Deepseek-VL配置
DEEPSEEK_MODEL_NAME=zamal/Deepseek-VL-1.3b-chat-4bit
DEEPSEEK_DEVICE=cuda

# ERNIE-VL配置（需要安装paddlepaddle）
ERNIE_MODEL_NAME=PaddlePaddle/ERNIE-ViL-2.0
ERNIE_DEVICE=cuda
```

### 3. 启动服务

```bash
cd backend/agriculture-app
python app.py
```

## API接口使用

### 1. 获取模型信息

```http
GET /api/v1/recognition
```

响应示例：
```json
{
  "code": 200,
  "data": {
    "name": "多模型图像识别API",
    "version": "3.0.0",
    "default_model": "qwen_vl",
    "available_models": [
      {
        "type": "qwen_vl",
        "name": "QWEN_VL",
        "description": "Qwen2.5-VL - 阿里通义千问视觉语言模型",
        "info": {
          "model_name": "Qwen/Qwen2.5-VL-7B-Instruct",
          "initialized": true,
          "device": "cuda"
        }
      }
    ]
  }
}
```

### 2. 获取所有可用模型

```http
GET /api/v1/recognition/models
```

### 3. 单模型图像识别

```http
POST /api/v1/recognition/identify
Content-Type: multipart/form-data
Authorization: Bearer <token>

# 表单数据：
# image: 图片文件
# task_type: 任务类型 (disease/crop/general)
# model_type: 模型类型 (qwen_vl/qwen3_vl/deepseek_vl/ernie_vl)
```

示例：
```bash
curl -X POST \
  http://localhost:5000/api/v1/recognition/identify \
  -H 'Authorization: Bearer <your_token>' \
  -F 'image=@path/to/image.jpg' \
  -F 'task_type=disease' \
  -F 'model_type=deepseek_vl'
```

### 4. 多模型对比识别

```http
POST /api/v1/recognition/compare
Content-Type: multipart/form-data
Authorization: Bearer <token>

# 表单数据：
# image: 图片文件
# task_type: 任务类型
# models: 要对比的模型列表（可多选）
```

示例：
```bash
curl -X POST \
  http://localhost:5000/api/v1/recognition/compare \
  -H 'Authorization: Bearer <your_token>' \
  -F 'image=@path/to/image.jpg' \
  -F 'task_type=disease' \
  -F 'models=qwen_vl' \
  -F 'models=deepseek_vl' \
  -F 'models=qwen3_vl'
```

### 5. 批量识别

```http
POST /api/v1/recognition/batch-identify
Content-Type: multipart/form-data
Authorization: Bearer <token>

# 表单数据：
# images: 多个图片文件
# task_type: 任务类型
# model_type: 模型类型
```

## Python代码使用示例

### 1. 使用模型管理器

```python
from utils.model_manager import get_model_manager, initialize_all_models, ModelType
from PIL import Image

# 初始化所有模型
manager = initialize_all_models()

# 获取可用模型
models = manager.get_available_models()
print(f"可用模型: {[m['type'] for m in models]}")

# 使用指定模型识别
image = Image.open('path/to/image.jpg')
result = manager.recognize_image(
    image=image,
    model_type=ModelType.DEEPSEEK_VL,
    task_type='disease'
)

if result['success']:
    print(f"病虫害名称: {result['disease_name']}")
    print(f"置信度: {result['confidence']}")
else:
    print(f"识别失败: {result['error']}")
```

### 2. 便捷函数使用

```python
from utils.model_manager import recognize_image_with_model

# 直接调用识别函数
result = recognize_image_with_model(
    image='path/to/image.jpg',
    model_type='qwen_vl',
    task_type='disease'
)
```

### 3. 模型对比

```python
from utils.model_manager import get_model_manager

manager = get_model_manager()
image_data = open('path/to/image.jpg', 'rb').read()

# 使用多个模型识别同一张图片
models_to_test = ['qwen_vl', 'deepseek_vl', 'qwen3_vl']
results = {}

for model_type in models_to_test:
    result = manager.recognize_image(
        image=image_data,
        model_type=ModelType(model_type) if hasattr(ModelType, model_type.upper()) else None,
        task_type='disease'
    )
    results[model_type] = result

# 对比结果
for model_type, result in results.items():
    if result['success']:
        print(f"{model_type}: {result['disease_name']} (置信度: {result['confidence']:.3f})")
    else:
        print(f"{model_type}: 识别失败 - {result['error']}")
```

## 测试

### 1. 运行测试脚本

```bash
# 测试多模型功能
python test_multi_models.py

# 测试原有Qwen模型
python test_qwen_vl.py

# 测试DeepSeek API
python test_deepseek.py
```

### 2. 手动测试

```python
from utils.model_manager import initialize_all_models
from PIL import Image
import requests

# 初始化模型
manager = initialize_all_models()

# 创建测试图片
img = Image.new('RGB', (224, 224), color='green')

# 测试各个模型
for model_info in manager.get_available_models():
    model_type = model_info['type']
    if model_info['info'].get('initialized'):
        result = manager.recognize_image(img, model_type=ModelType(model_type.split('_')[0].upper() + '_VL'))
        print(f"{model_type}: {'成功' if result['success'] else '失败'}")
```

## 性能优化建议

### 1. GPU配置

- 确保CUDA环境正确配置
- 根据GPU内存选择合适的模型大小
- 使用float16精度减少内存占用

### 2. 模型选择策略

- **Qwen2.5-VL**: 平衡性能和准确性的首选
- **Deepseek-VL**: 轻量级选择，适合资源受限环境
- **Qwen3-VL**: 最新版本，可能有更好的性能
- **ERNIE-VL**: 需要paddlepaddle环境，中文优势明显

### 3. 批处理优化

```python
# 使用批量识别接口
results = []
for image_batch in image_batches:
    result = manager.batch_recognize(image_batch, task_type='disease')
    results.extend(result)
```

## 故障排除

### 1. 模型加载失败

- 检查网络连接
- 验证HuggingFace模型名称
- 确认GPU内存充足

### 2. 识别精度问题

- 调整temperature参数
- 使用更高质量的输入图像
- 尝试不同的模型

### 3. 性能问题

- 减少图像尺寸
- 使用更小的模型
- 启用模型量化

## 更新日志

### v3.0.0
- 集成Qwen2.5-VL、Qwen3-VL、Deepseek-VL、ERNIE-VL模型
- 新增模型管理器和统一接口
- 支持模型对比和批量识别
- 新增多重API接口

### v2.0.0
- 原有Qwen2.5-VL集成
- 基础图像识别功能

## 许可证

本项目采用MIT许可证，详见LICENSE文件。