# AI赋农——农业病虫害 RAG 智能问答与辅助诊断平台

AI赋农面向农业生产场景，提供病虫害知识检索、文字问答、图片辅助识别、语音转文字、多轮问诊和诊断建议等功能。系统采用 Vue 3、FastAPI、MySQL/SQLite 和 RAG 架构，可通过 Docker 部署。

**全本地推理**：默认 `LOCAL_ONLY=true`，文本由本机 Ollama（`qwen2.5`）生成、图像由本地 YOLOv11 + MobileNetV3 诊断、语音由 FunASR 识别，全链路不出网、不需要任何云端 API Key。部署前须先在宿主机 `ollama serve` 并 `ollama pull qwen2.5:latest`。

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
- backend/data/vector_store：**RAG 向量索引**（`generations/<stamp>/` + `current.json` 指针，当前生效 7927 块）
- agri-wiki：两层语料。`raw/` 为事实源原始资料，`wiki/` 为整理层词条（改完须发布索引才可检索）
- docker-compose.yml：MySQL、后端、前端编排
- project_plan_assets：项目展示截图

> 顶层 `data/` 为空目录，**不承载索引**，也刻意不在 compose 中挂载到 `/app/data`（挂载会覆盖容器内索引，导致 RAG 静默失效）。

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

常用配置项包括（前 6 项为数据库与密钥，必须改；其后为本地推理与检索参数）：

    USE_MYSQL=true
    MYSQL_HOST=mysql
    MYSQL_PORT=3306
    MYSQL_USER=root
    MYSQL_PASSWORD=请设置强密码
    MYSQL_ALLOW_ROOT=true
    SECRET_KEY=请设置随机密钥
    LOCAL_ONLY=true
    ALLOW_CLOUD_API=false
    OLLAMA_BASE_URL=http://host.docker.internal:11434
    OLLAMA_DEFAULT_MODEL=qwen2.5:latest
    RAG_ENABLED=true
    RAG_TOP_K=3
    RAG_RERANK=false
    RAG_EMBED_MODEL=BAAI/bge-base-zh-v1.5

云端 provider 的 Key（`DEEPSEEK_API_KEY` / `DASHSCOPE_API_KEY` / `ZHIPU_API_KEY` / `OPENAI_API_KEY`）**在默认配置下不需要填写**，代码路径保留但仅在 `LOCAL_ONLY=false` 且 `ALLOW_CLOUD_API=true` 时才启用。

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

RAG 语料位于 `agri-wiki`，分两层：

- `agri-wiki/raw/`：事实源，原始资料（PDF/网页/公文），是内容唯一权威来源；
- `agri-wiki/wiki/`：整理层，`concepts/`、`entities/`、`sources/` 下的 Markdown 词条，面向检索做了结构化改写。

**改完 `wiki/` 必须重建并发布索引才会生效**（仅改文件不重新发布，线上仍检索到旧内容）：

    cd backend
    python -m app.services.rag.indexer      # 生成 generations/<新时间戳>/

索引以「分代目录 + `current.json` 指针」原子切换，发布失败不会污染线上库。

网页管理端上传的单篇文档走 `KNOWLEDGE_BASE_DIR`（默认 `backend/data/knowledge_base`）暂存，与上述批量语料是两条链路。更新索引前应保留原始资料与来源信息，并对涉及农药、检疫和安全间隔期的内容进行人工复核。

## 语音识别说明

流程为：浏览器获取麦克风权限 → 录音 → 后端 `/api/chat/audio/transcribe` → 本地语音模型识别（普通话/粤语走 FunASR SenseVoice，客家话走 CPU 模型）→ 文字回填输入框。

如果提示识别失败，请检查：

1. 浏览器是否允许当前域名访问麦克风（`localhost` 可用，非 HTTPS 的局域网 IP 不行）；
2. 是否使用 Chrome 或 Edge；
3. 本地 ASR 模型是否就位：容器内 `/opt/wsyue-asr`（`LOCAL_ASR_ROOT`）、客家话 INT8 模型 `backend/data/asr/hakka-int8`（`LOCAL_HAKKA_CT2_ROOT`）；
4. 首次识别需加载模型，冷启动约 40 秒，属正常现象，请勿重复点击；
5. 后端健康检查与 Docker 日志是否正常（ASR 异常会以 warning 级别记录堆栈）。

## 使用边界

系统输出属于农业生产辅助建议，不等同于最终诊断或用药处方。遇到大面积暴发、疑似检疫性病害、用药安全风险或重大经济损失时，应联系当地植保植检机构或农技人员确认。

## 测试与检查

    py -3 -m compileall -q backend/app
    docker compose ps
    docker compose logs --tail=100 backend

前端主要入口包括：/、/diagnosis、/knowledge、/cases、/history、/favorites、/feedback、/notifications、/privacy、/settings 和 /admin。

## 许可证

MIT License。使用第三方农业资料、模型和数据集时，应遵守其授权协议并保留来源说明。

