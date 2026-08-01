# AI赋农 - 农业病虫害智能问答系统

基于大语言模型与RAG（检索增强生成）技术的农业病虫害智能问答系统，为农户和农业技术人员提供专业的病虫害诊断和防治建议。

## 项目简介

本系统采用前后端分离架构，集成多种AI模型服务，支持文字对话、图片识别、语音交互等多种交互方式，旨在帮助用户快速准确地识别农作物病虫害问题，并提供科学的防治方案。

## 技术栈

### 前端
- **框架**: Vue 3 + TypeScript
- **构建工具**: Vite
- **UI组件库**: Element Plus
- **状态管理**: Pinia
- **样式**: SCSS

### 后端
- **框架**: FastAPI
- **ORM**: SQLAlchemy
- **数据库**: MySQL（支持SQLite降级）
- **认证**: JWT + bcrypt
- **AI服务**: 
  - DeepSeek (文本对话)
  - 阿里云通义 (图片识别、语音交互)
  - OpenAI (可选)

## 功能特性

- 🔐 **用户认证系统** - 安全的注册/登录机制，JWT Token认证
- 💬 **智能对话** - 基于大语言模型的病虫害问答，支持流式输出
- 🖼️ **图片识别** - 上传病虫害图片，AI智能识别并给出诊断建议
- 🎙️ **语音交互** - 支持语音输入（ASR）和语音输出（TTS）
- 📁 **多会话管理** - 创建、管理多个对话会话，历史记录持久化
- 🔄 **多模型支持** - 支持多种AI服务商，自动降级切换
- 📎 **文件管理** - 图片上传、存储和管理

## 目录结构

```
.
├── backend/                  # 后端代码
│   ├── app/
│   │   ├── main.py          # 应用入口
│   │   ├── config.py        # 配置管理
│   │   ├── database.py      # 数据库连接
│   │   ├── models/          # 数据模型
│   │   ├── routers/         # API路由
│   │   ├── services/        # 业务逻辑
│   │   │   └── ai/          # AI服务提供商
│   │   │       ├── deepseek.py
│   │   │       ├── tongyi.py
│   │   │       ├── openai.py
│   │   │       └── provider_manager.py
│   │   └── __init__.py
│   ├── data/
│   │   └── init_mysql.sql   # 数据库初始化脚本
│   ├── .env                 # 环境配置（需自行创建）
│   ├── .env.example         # 环境配置示例
│   └── requirements.txt     # Python依赖
├── frontend/                # 前端代码
│   ├── src/
│   │   ├── api/            # API接口
│   │   ├── components/     # Vue组件
│   │   ├── views/          # 页面视图
│   │   ├── stores/         # Pinia状态管理
│   │   ├── router/         # 路由配置
│   │   ├── utils/          # 工具函数
│   │   ├── types/          # TypeScript类型定义
│   │   ├── styles/         # 全局样式
│   │   └── App.vue         # 根组件
│   ├── vite.config.ts      # Vite配置
│   └── package.json
└── README.md
```

## 快速开始

### 环境要求

- Python 3.8+
- Node.js 18+
- MySQL 5.7+

### 后端部署

1. **进入后端目录**
```bash
cd backend
```

2. **安装依赖**
```bash
pip install -r requirements.txt
```

3. **配置环境变量**

复制 `.env.example` 为 `.env` 并填写实际配置：
```bash
cp .env.example .env
```

配置项说明：
```env
# 数据库配置
USE_MYSQL=true
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_password
MYSQL_DATABASE=ai_assistant

# JWT密钥
SECRET_KEY=your-secret-key-change-in-production

# AI服务配置（至少配置一个）
DEEPSEEK_API_KEY=sk-xxx        # DeepSeek API Key
DASHSCOPE_API_KEY=sk-xxx       # 阿里云通义API Key（图片/语音功能）
OPENAI_API_KEY=sk-xxx          # OpenAI API Key（可选）
```

4. **初始化数据库**
```bash
mysql -u root -p < data/init_mysql.sql
```

5. **启动后端服务**
```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080 --reload
```

后端API文档访问: http://127.0.0.1:8080/docs

### 前端部署

1. **进入前端目录**
```bash
cd frontend
```

2. **安装依赖**
```bash
npm install
```

3. **启动开发服务器**
```bash
npm run dev
```

前端页面访问: http://localhost:5174

4. **构建生产版本**
```bash
npm run build
```

## API接口

### 认证接口
- `POST /api/auth/register` - 用户注册
- `POST /api/auth/login` - 用户登录

### 会话接口
- `GET /api/sessions` - 获取会话列表
- `POST /api/sessions` - 创建新会话
- `DELETE /api/sessions/{id}` - 删除会话
- `GET /api/sessions/{id}/messages` - 获取会话消息

### 对话接口
- `POST /api/chat` - 发送消息（普通）
- `POST /api/chat/stream` - 发送消息（流式）
- `POST /api/chat/vision` - 图片识别分析

### 语音接口
- `POST /api/chat/audio/transcribe` - 语音转文字
- `POST /api/chat/audio/synthesize` - 文字转语音

### 文件接口
- `POST /api/files/upload` - 上传文件
- `GET /api/files/{filename}` - 获取文件
- `DELETE /api/files/{filename}` - 删除文件

## 数据库模型

### users 用户表
| 字段 | 类型 | 说明 |
|------|------|------|
| id | VARCHAR(36) | 主键 UUID |
| username | VARCHAR(50) | 用户名（唯一）|
| password_hash | VARCHAR(255) | 密码哈希 |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

### chat_sessions 会话表
| 字段 | 类型 | 说明 |
|------|------|------|
| id | VARCHAR(36) | 主键 UUID |
| user_id | VARCHAR(36) | 用户ID（外键）|
| title | VARCHAR(200) | 会话标题 |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

### messages 消息表
| 字段 | 类型 | 说明 |
|------|------|------|
| id | VARCHAR(36) | 主键 UUID |
| session_id | VARCHAR(36) | 会话ID（外键）|
| role | VARCHAR(20) | 角色（user/assistant）|
| content | TEXT | 消息内容 |
| reasoning_content | TEXT | 推理过程 |
| created_at | DATETIME | 创建时间 |

## AI服务提供商

系统支持多个AI服务提供商，可在设置中切换：

| 提供商 | 功能 | 配置项 |
|--------|------|--------|
| DeepSeek | 文本对话 | DEEPSEEK_API_KEY |
| 通义万象 | 图片识别、语音交互 | DASHSCOPE_API_KEY |
| OpenAI | 文本对话 | OPENAI_API_KEY |

系统具备自动降级机制，当首选服务商不可用时自动切换到备用服务。

## 注意事项

1. **生产环境配置**：请务必修改 `SECRET_KEY` 为强随机密钥
2. **API费用**：各AI服务提供商按调用量计费，请注意用量监控
3. **文件存储**：上传文件存储在 `backend/uploads/` 目录，请确保磁盘空间充足
4. **数据库降级**：未配置MySQL时，系统自动使用SQLite作为降级方案

## License

MIT License
