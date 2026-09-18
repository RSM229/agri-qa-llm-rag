# AI赋农——农业病虫害 RAG 智能问答与辅助诊断平台

AI赋农面向农业生产场景，提供病虫害知识检索、文字问答、图片辅助识别、语音转文字、多轮问诊和诊断建议等功能。系统采用 Vue 3、FastAPI、MySQL/SQLite 和 RAG 架构，可通过 Docker 部署。

## 当前 Web 端功能

- 问答首页：文字提问、常见问题、多轮会话和流式回答
- 图片分析：上传作物图片，返回识别结果、候选病害和置信度
- 语音转文字：支持普通话，并提供粤语、客家话入口
- 智能诊断：采集作物、症状、环境和图片信息，输出初步判断、依据、防治建议及免责声明
- 农业知识库：关键词搜索、分类筛选、作物/病虫害筛选、来源和更新时间展示
- 典型案例库：案例检索、专家或官网资料标识和防治建议
- 历史记录、收藏、反馈、通知、隐私和安全设置
- 管理员页面：用户、知识、案例、反馈和系统统计管理

## 技术架构

浏览器 → Vue 3 + TypeScript + Pinia + Element Plus + Vite → Nginx → FastAPI → MySQL/SQLite、RAG 和模型服务。

主要目录：

- frontend：Web 前端
- backend：FastAPI 后端
- data：知识库、向量索引和运行数据
- docker-compose.yml：MySQL、后端、前端编排
- project_plan_assets：项目展示截图

## Docker 启动

要求已安装 Docker Desktop，并确保 Docker Engine 正常运行。

    docker compose build
    docker compose up -d
    docker compose ps

本机访问：

- Web：http://localhost:8080
- 后端健康检查：http://localhost:8000/api/health
- API 文档：http://localhost:8000/docs

首次部署或代码更新后执行：

    docker compose up -d --build

停止服务：

    docker compose down

## 外网访问

外网访问需要在部署主机上配置安全的反向代理或内网穿透。Tailscale Funnel 示例：

    tailscale funnel --bg 8080
    tailscale funnel status

生产环境建议使用正式域名、HTTPS、访问控制和防火墙规则，不要公开数据库端口。

## 配置说明

复制 backend/.env.example 为 backend/.env，并按实际环境填写。

常用配置项包括：

    USE_MYSQL=true
    MYSQL_HOST=mysql
    MYSQL_PORT=3306
    MYSQL_USER=ai_user
    MYSQL_PASSWORD=请设置强密码
    MYSQL_DATABASE=ai_assistant
    SECRET_KEY=请设置随机密钥
    DEEPSEEK_API_KEY=your_key
    DASHSCOPE_API_KEY=your_key
    ZHIPU_API_KEY=your_key
    OPENAI_API_KEY=your_key
    RAG_ENABLED=true
    RAG_TOP_K=5
    RAG_EMBED_MODEL=BAAI/bge-base-zh-v1.5

不要把真实 API Key、数据库密码、手机号或生产数据提交到 Git。

## 本地开发

后端：

    cd backend
    python -m venv venv
    .\venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

前端：

    cd frontend
    npm install
    npm run dev

生产构建：

    cd frontend
    npm run build

## 知识库维护

知识资料放入 data/knowledge_base/，支持 Markdown、TXT、JSON、JSONL、PDF 和 DOCX。结构化记录建议包含标题、内容、分类、作物、病虫害名称、来源和来源链接。

更新知识库或向量索引前，应保留原始资料和来源信息，并对涉及农药、检疫和安全间隔期的内容进行人工复核。

## 语音识别说明

流程为：浏览器获取麦克风权限 → 录音 → 后端 /api/chat/audio/transcribe → 语音模型识别 → 文字回填输入框。

如果提示识别失败，请检查：

1. 浏览器是否允许当前 HTTPS 域名访问麦克风；
2. 是否使用 Chrome 或 Edge；
3. DASHSCOPE_API_KEY 是否有效并已加载到后端容器；
4. 后端健康检查和 Docker 日志是否正常。

## 使用边界

系统输出属于农业生产辅助建议，不等同于最终诊断或用药处方。遇到大面积暴发、疑似检疫性病害、用药安全风险或重大经济损失时，应联系当地植保植检机构或农技人员确认。

## 测试与检查

    py -3 -m compileall -q backend/app
    docker compose ps
    docker compose logs --tail=100 backend

前端主要入口包括：/、/diagnosis、/knowledge、/cases、/history、/favorites、/feedback、/notifications、/privacy、/settings 和 /admin。

## 许可证

MIT License。使用第三方农业资料、模型和数据集时，应遵守其授权协议并保留来源说明。

