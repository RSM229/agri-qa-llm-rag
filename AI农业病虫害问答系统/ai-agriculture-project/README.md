# 农产品病虫害智能问答系统

## 项目简介

本项目是一个基于人工智能的农产品病虫害智能问答系统，旨在为农业从业者提供专业的病虫害防治、施肥指导、种植技术等方面的技术支持。系统集成了多模态AI模型，支持文本问答和图像识别功能。

## 运行环境

### 必需环境
- **Python 3.8 或更高版本**（建议使用 Python 3.9 或 3.10）
- **操作系统**: Windows 10/11, macOS 10.15+, Linux (Ubuntu 18.04+)
- **内存**: 至少 8 GB RAM（推荐 16 GB）
- **存储空间**: 至少 20 GB 可用空间（用于模型文件）
- **网络**: 需要稳定的网络连接（用于AI API调用）

### 开发工具（可选）
- **VS Code** 或其他代码编辑器
- **Git**: 用于版本控制
- **Postman** 或类似工具：用于API测试

## 依赖库及安装命令

### 步骤 1: 克隆或下载项目

如果您有Git，使用以下命令克隆项目：
```bash
git clone <项目地址>
cd ai-agriculture-project
```

或者直接下载项目ZIP文件并解压。

### 步骤 2: 进入后端目录

```bash
cd backend/agriculture-app
```

### 步骤 3: 创建虚拟环境（推荐）

**Windows 系统**:
```bash
python -m venv venv
venv\Scripts\activate
```

**macOS/Linux 系统**:
```bash
python3 -m venv venv
source venv/bin/activate
```

### 步骤 4: 升级 pip

```bash
python -m pip install --upgrade pip
```

### 步骤 5: 安装依赖包

**方法一：使用 requirements.txt（推荐）**
```bash
pip install -r requirements.txt
```

**方法二：使用自动化安装脚本**
```bash
python install_dependencies.py
```

### 主要依赖库说明

- **Flask 2.3.3**: Web框架
- **PyTorch 2.0.0**: 深度学习框架
- **Transformers 4.35.0+**: 用于多模态模型
- **Flask-SQLAlchemy 3.0.5**: 数据库ORM
- **Flask-JWT-Extended 4.5.2**: JWT认证
- **OpenCV-Python 4.8.0.76**: 图像处理
- **NumPy 1.26.0+**: 数值计算
- **Pandas 2.0.3**: 数据处理

## 详细运行步骤

### 步骤 1: 配置环境变量

系统支持环境变量配置，创建 `.env` 文件或使用现有的 `.env.local` 文件。

**可选配置项**:
```env
# 数据库配置
DATABASE_URL=sqlite:///instance/agricultural_disease_qa.db

# JWT密钥
JWT_SECRET_KEY=your-secret-key-here

# API配置
API_PORT=5000
API_HOST=127.0.0.1

# AI模型配置
MODEL_DEVICE=cuda  # 或 cpu
ENABLE_MODELS=qwen,deepseek  # 启用的模型
```

**注意**: 如果不创建 `.env` 文件，系统将使用默认配置。

### 步骤 2: 初始化数据库

首次运行时，系统会自动创建SQLite数据库并初始化数据表。数据库文件位于 `backend/agriculture-app/instance/` 目录下。

如果需要手动初始化知识库，运行：
```bash
python init_knowledge_base.py
```

### 步骤 3: 启动应用

**方法一：使用启动脚本（推荐）**
```bash
python app.py
```

启动脚本会自动：
- 检查Python版本
- 安装缺失的依赖
- 验证环境配置
- 启动应用服务

**方法二：直接启动**
```bash
python app.py
```

**方法三：仅检查环境而不启动**
```bash
python start_app.py --check-only
```

### 步骤 4: 验证服务启动

启动成功后，您会看到类似以下输出：
```
========================================
农产品病虫害智能问答系统启动成功
========================================
服务地址: http://localhost:5000
API文档: http://localhost:5000/api/v1
健康检查: http://localhost:5000/health
========================================
```

您可以访问以下地址验证：
- **主页面**: http://localhost:5000
- **健康检查**: http://localhost:5000/health
- **API信息**: http://localhost:5000/api/v1

### 步骤 5: 使用测试账号登录

系统已预置测试账号：

```
用户类型: 农民用户
手机号: 13800138000
密码: Test123456
```

使用以下命令获取访问令牌：
```bash
curl -X POST http://localhost:5000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "13800138000",
    "password": "Test123456"
  }'
```

响应示例：
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "refresh_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "user": {
    "id": 1,
    "phone": "13800138000",
    "role": "farmer"
  }
}
```

## 使用方法

### 智能问答功能

使用获取的令牌进行智能问答：

```bash
curl -X POST http://localhost:5000/api/v1/qa/ask \
  -H "Authorization: Bearer <YOUR_TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{
    "question": "小麦白粉病如何防治？",
    "type": "disease"
  }'
```

### 图像识别功能

上传作物图像进行病虫害识别：

```bash
curl -X POST http://localhost:5000/api/v1/recognize \
  -H "Authorization: Bearer <YOUR_TOKEN>" \
  -F "file=@path/to/your/image.jpg"
```

### 查看问答历史

```bash
curl -X GET http://localhost:5000/api/v1/qa/history \
  -H "Authorization: Bearer <YOUR_TOKEN>"
```

## 主要功能

### 1. 智能问答系统
- 病虫害防治指导
- 施肥建议
- 种植技术指导
- 气象服务分析

### 2. 图像识别
- 基于多模态AI模型的作物病害识别
- 支持常见农作物病虫害检测

### 3. 知识库管理
- 专业的农业知识库
- 实时更新农业知识

### 4. 用户管理
- 用户注册登录
- 角色权限管理（农民用户、农业专家等）
- 问答历史记录

## 项目结构

```
ai-agriculture-project/
├── backend/
│   └── agriculture-app/
│       ├── app.py                  # 主应用程序入口
│       ├── start_app.py            # 启动脚本
│       ├── init_knowledge_base.py  # 知识库初始化脚本
│       ├── install_dependencies.py  # 依赖安装脚本
│       ├── requirements.txt        # Python依赖包列表
│       ├── config/                 # 配置文件
│       ├── api/                    # API路由模块
│       │   ├── auth.py            # 认证API
│       │   ├── qa.py              # 问答API
│       │   ├── recognition.py     # 图像识别API
│       │   ├── knowledge.py       # 知识库API
│       │   └── ...
│       ├── utils/                  # 工具模块
│       ├── models/                 # AI模型文件
│       │   ├── qwen2.5-vl/        # Qwen模型
│       │   └── deepseek-vl2/      # DeepSeek模型
│       ├── templates/              # 前端模板
│       ├── instance/               # 数据库文件
│       └── logs/                   # 日志文件
├── docs/                           # 文档目录
└── README.md                       # 本文件
```

## 常见问题解决

### 问题 1: 安装依赖时出现包冲突

**解决方案**:
```bash
# 使用虚拟环境隔离依赖
python -m venv venv
venv\Scripts\activate

# 清理缓存
pip cache purge

# 重新安装
pip install -r requirements.txt --no-cache-dir
```

### 问题 2: 端口 5000 被占用

**解决方案**:

**Windows**:
```cmd
netstat -ano | findstr :5000
taskkill /PID <进程ID> /F
```

**macOS/Linux**:
```bash
lsof -ti:5000 | xargs kill -9
```

或者修改 `app.py` 中的端口号。

### 问题 3: 模型加载失败或内存不足

**解决方案**:
1. 检查可用内存是否充足（至少8GB）
2. 在 `.env` 文件中设置 `MODEL_DEVICE=cpu` 使用CPU模式（较慢但内存要求更低）
3. 只启用部分模型：`ENABLE_MODELS=qwen`

### 问题 4: "No module named 'xxx'" 错误

**解决方案**:
```bash
# 确保虚拟环境已激活
venv\Scripts\activate

# 重新安装依赖
pip install -r requirements.txt

# 或使用启动脚本自动修复
python start_app.py
```

### 问题 5: 认证失败 (401错误)

**解决方案**:
```bash
# 重建测试用户
python fix_auth.py

# 或者注册新用户
curl -X POST http://localhost:5000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "phone": "您的手机号",
    "password": "密码123",
    "confirm_password": "密码123"
  }'
```

## 测试工具

### 环境检查
```bash
python start_app.py --check-only
```

### 完整功能测试
```bash
python test_qa_complete.py
```

### 认证测试
```bash
python test_auth.py
```

### 日志查看
日志文件位置：`backend/agriculture-app/logs/app.log`

## 性能优化建议

1. **使用CUDA加速**: 如果有NVIDIA GPU，确保安装了CUDA Toolkit并设置 `MODEL_DEVICE=cuda`
2. **模型选择**: 根据硬件资源选择合适的模型，Qwen模型通常比DeepSeek模型更快
3. **数据库优化**: 生产环境建议使用MySQL或PostgreSQL替代SQLite
4. **缓存配置**: 启用Redis缓存可大幅提升响应速度

## 开发说明

### 添加新的API端点
在 `backend/agriculture-app/api/` 目录下创建新的API模块，然后在 `app.py` 中注册路由。

### 添加新的AI模型
1. 将模型文件放置到 `backend/agriculture-app/models/` 目录
2. 在 `backend/agriculture-app/utils/model_manager.py` 中添加模型加载逻辑
3. 更新配置文件启用新模型

### 修改知识库
编辑知识库数据文件，然后运行：
```bash
python init_knowledge_base.py
```

## 联系与支持

如果您遇到问题或有建议欢迎反馈！

项目文档：
- 项目介绍：`docs/项目介绍文档.md`
- AI编程使用报告：`docs/AI编程使用报告.md`
- 多模型使用指南：`backend/agriculture-app/MULTI_MODEL_USAGE.md`
- 知识库使用指南：`backend/agriculture-app/KNOWLEDGE_USAGE.md`

## 许可证

本项目为农产品智能农业技术支持系统，旨在为农业从业者提供专业的病虫害防治和种植技术指导。

---

**祝您使用愉快！** 🌾