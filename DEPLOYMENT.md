> 2026-10-29 安全与数据库升级已调整：请先按 [G-001–G-015 升级说明](docs/global-fixes-20261029.md) 配置必填凭据、迁移数据库并迁移上传卷。下文旧示例若有默认密码或源码挂载，以该说明和当前 Compose 为准。

# 面向农业病虫害的 RAG 智能问答系统 - 整体部署文档

本项目包含三个端：

| 端 | 目录 | 技术栈 |
| --- | --- | --- |
| Web 前端 | `frontend/` | Vue 3 + Vite + Element Plus |
| 后端服务 | `backend/` | FastAPI + SQLAlchemy + MySQL + RAG 向量检索 |
| 微信小程序 | `miniprogram/` | 原生微信小程序 |

三端共享同一个后端 API，`miniprogram/` 是新增端，Web 版功能保持不变。

---

## 1. 部署前准备

- 一台可运行 Python 3.9+ 的服务器（Windows / Linux 均可），推荐 Linux（Ubuntu 22.04 或 CentOS 7+）
- MySQL 8.0（示例库名 `ai_assistant`）
- **本机 Ollama 服务**（默认 `LOCAL_ONLY=true`，文本生成全部走本地，不依赖任何云端 API Key）：
  `ollama serve` 常驻 + `ollama pull qwen2.5:latest`
- 微信小程序已注册并完成认证（获取 `AppID` 与 `AppSecret`，仅小程序端需要）

> 云端大模型 Key（DeepSeek / 智谱 / 通义 / OpenAI）**在默认配置下不需要**。如需临时切云端，须同时设 `LOCAL_ONLY=false` 与 `ALLOW_CLOUD_API=true`。

---

## 2. 后端部署

### 2.1 创建数据库

```sql
CREATE DATABASE IF NOT EXISTS ai_assistant DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
```

### 2.2 配置环境变量

```bash
cd backend
cp .env.example .env
```

编辑 `.env`，重点填写：

```ini
# 数据库
USE_MYSQL=true
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=你的MySQL密码
MYSQL_DATABASE=ai_assistant

# 安全密钥（生产环境务必更换）
SECRET_KEY=一个足够长的随机字符串

# 全本地推理（默认）
LOCAL_ONLY=true
ALLOW_CLOUD_API=false
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_DEFAULT_MODEL=qwen2.5:latest

# RAG 向量检索
RAG_ENABLED=true
RAG_TOP_K=3
RAG_RERANK=false

# 微信小程序
WX_APPID=你的小程序AppID
WX_SECRET=你的小程序AppSecret

# 跨域（小程序不校验跨域，可按需保留）
CORS_ORIGINS=["http://localhost:5173"]
```

### 2.3 安装依赖并启动

```bash
cd backend
pip install -r requirements.txt
# 首次运行会自动建表、补齐新增字段（如 wechat_openid）、初始化知识索引
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

也可用 `python app/main.py` 启动（等价于 `uvicorn --reload` 开发模式）。

> 说明
> - 数据库表由 `app/database.py` 在启动时自动创建/轻量迁移（ALTER TABLE），无需手动执行 SQL。
> - RAG 向量库持久化在 `backend/data/vector_store`（`generations/<stamp>/` + `current.json` 指针）；当前生效代 7927 块。
> - 语料在 `agri-wiki/raw`（事实源）与 `agri-wiki/wiki`（整理层），**不是** `data/knowledge_base`（后者只是网页上传文档的暂存目录）。
> - sentence-transformers 首次加载 `BAAI/bge-base-zh-v1.5` 会联网下载模型，耗时较长，需网络可达。
> - 容器部署时 Ollama 走宿主服务，`OLLAMA_BASE_URL` 须设为 `http://host.docker.internal:11434`（compose 已配 `extra_hosts`）。
> - **不要把顶层 `./data` 挂到 `/app/data`**：空目录会覆盖容器内索引，RAG 静默退化为纯大模型。
> - **必须把宿主的 HuggingFace 缓存只读挂进容器**（BGE 权重来源）：compose 里为 `${HF_CACHE_DIR:-./.hf-cache}:/root/.cache/huggingface:ro`，在项目根 `.env` 写 `HF_CACHE_DIR=...`（本机为 `C:/Users/CSM/.cache/huggingface`）。漏挂会让模型加载失败，表现同样是"静默退化"。

### 2.4 启动校验

```bash
curl http://127.0.0.1:8000/api/health
```

返回 `{"storage":"ok", "rag_enabled":true, ...}` 即启动成功。

> ⚠️ `rag_enabled:true` **不等于** RAG 真的在工作。除索引目录缺失外，还有一种更隐蔽的失败：镜像里缺 `sentence-transformers` 或它的隐式依赖 `datasets`，此时**索引文件完好、`index_loaded` 仍为 true**，但任何检索都会抛 `ImportError` 并被吞掉，退化为纯大模型作答。
>
> 现在 `/api/health` 的 `rag` 字段会单独给出 `embedder_available`（向量化后端能否 import）与 `ready`（= `index_loaded && embedder_available`）。**`rag.ready:true` 且流式响应里出现 `sources` 事件**，才算 RAG 真正生效。

---

### 2.5 容器化部署（Docker Compose）

```bash
# 项目根目录；HF_CACHE_DIR 写在根 .env（见下），避免容器重建后丢掉模型缓存挂载
docker compose up -d --build
```

容器化的三个必须项，缺任何一个都会让 RAG "看着正常、实际不工作"：

1. **挂载宿主的 HuggingFace 缓存**：`${HF_CACHE_DIR:-./.hf-cache}:/root/.cache/huggingface:ro`。BGE 权重来自宿主缓存，不挂则模型加载失败。根 `.env` 写 `HF_CACHE_DIR=你的路径`。
2. **不要挂 `./data:/app/data`**：顶层 `data/` 是空目录，会覆盖容器内索引。
3. **按 `backend/requirements.lock.txt` 构建**：`backend/requirements.txt` 只有 11 个直接依赖，与真实环境脱节（缺 `httpx`、`python-multipart`、`openai` 等 60 余个包，`fastapi`/`pydantic` 主版本也不同）。Dockerfile 已改为安装 lock 文件，并在构建期断言 `datasets`/`sentence-transformers`/`transformers`/`httpx` 可导入——依赖缺失直接 build 失败，而不是上线后才发现检索静默失效。

> 升级依赖的正确顺序：改 `requirements.txt` → 在容器内验证 → `pip freeze` 重新导出 `requirements.lock.txt` → `docker compose build` 复验。

---

## 3. 微信小程序部署

### 3.1 本地联调（开发模式）

1. 用微信开发者工具「导入项目」选择 `miniprogram/` 目录，填入你自己的 `AppID`（`project.config.json` 中的 `appid` 需替换）。
2. 保证后端已在 `127.0.0.1:8000` 运行。
3. 开发者工具「详情 → 域名信息 → 不校验合法域名」勾选（本地调试必需）。点击最右上角的两个三角图标开启「调试模式」(真机可直接预览)。
4. 小程序会用 `wx.login` 获取 code → 调 `POST /api/auth/wx-login` → 后端用 AppSecret 换 openid，自动注册并返回 Token。首次需在「我的」页手动或自动登录。

### 3.2 修改真实接口地址

- 开发环境默认 `http://127.0.0.1:8000`，位于 `miniprogram/utils/request.js` 的 `BASE_URL`。
- 上线前改为你的公网地址，例如：

```js
const BASE_URL = 'https://api.your-domain.com'
```

### 3.3 真机调试与公网访问

微信小程序正式环境强制要求 **HTTPS + 已备案域名 + request 合法域名配置**。本地上真机（体验版/开发版）可先用内网穿透：

- 穿透方案任选：内网穿透工具（如 natapp、cpolar、花生壳）将本机 `8000` 映射为公网 HTTPS 域名，在开发者工具「详情 → 域名信息」临时添加（开发版有效）。
- 服务器生产环境则只需配置 Nginx + SSL 证书反向代理到 `127.0.0.1:8000`。

### 3.4 微信公众平台侧配置

在「微信公众平台 → 开发管理 → 开发设置 → 服务器域名」中：

| 配置项 | 值 |
| --- | --- |
| request 合法域名 | `https://api.your-domain.com`（后端域名） |
| uploadFile 合法域名 | 同上 |
| downloadFile 合法域名 | 同上（如有图片诊断/语音资源） |

若使用了音视频能力（录音），还需在小程序管理后台开通相应权限。

### 3.5 提审与上架

1. 在开发者工具「上传」代码，进入「版本管理 → 开发版本」提交审核。
2. 审核前确认：功能可用、无越权、类目选择「工具/农业」或「教育」等，隐私协议补充「用户信息/位置/麦克风（语音问诊）」声明（微信会要求）。
3. 审核通过后「全量发布」。

---

## 4. Web 前端部署（保留原系统）

```bash
cd frontend
npm install
npm run build   # 产物在 frontend/dist
```

将 `dist` 部署到 Nginx，并反向代理 `/api` 到后端 `8000`：

```nginx
server {
    listen 80;
    server_name your-web-domain.com;

    root /var/www/frontend;
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
    # SSE 需要关闭缓冲
    location /api/chat/stream {
        proxy_pass http://127.0.0.1:8000;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 600s;
    }
}
```

---

## 5. 生产环境注意事项

1. **HTTPS**：小程序 request/uploadFile/downloadFile 合法域名必须是 HTTPS，配置有效 SSL 证书。
2. **密钥安全**：`.env` 中 `SECRET_KEY`、各 AI Key、`WX_SECRET` 不要提交到 Git（`.gitignore` 已忽略）。
3. **SSE 流式**：聊天页使用 `wx.request` + `enableChunked`（基础库 ≥ 2.20.1）边收边解析；低版本基础库或无法分块时，`utils/stream.js` 会自动降级为完整响应一次性解析（`parse one-shot`），无需改代码。
4. **MySQL 字符集**：必须 utf8mb4，避免生僻字/emoji 报错。
5. **RAG 索引**：镜像/仓库不携带向量索引时须先建库（`cd backend && python -m app.services.rag.indexer`），否则系统会退化为纯大模型作答（`health` 仍报 `rag_enabled:true`，易误判）。模型下载与首次加载较慢，建议部署后先跑一次问答确认 `sources` 有返回。
6. **全本地推理依赖**：宿主机 Ollama 必须常驻（`ollama serve`），且模型已 pull；否则所有问答/诊断会超时或报错。容器内另有 ASR/TTS 本地依赖（`espeak-ng`、FunASR 权重）。
7. **备份**：定期备份 MySQL 数据库与 `backend/data/vector_store`、`backend/uploads`。
8. **限流/审计**：管理端（专家/管理员角色）接口由 `require_role` 鉴权，生产建议再加 IP 白名单或网关限流。

---

## 6. 常见问题（FAQ）

- **小程序请求报「url not in domain list」**：开发者工具勾选「不校验合法域名」仅调试有效；线上必须配置 request 合法域名。
- **wx-login 返回 AppID 配置错误**：检查 `.env` 的 `WX_APPID/WX_SECRET`，且小程序为「已发布/体验版可用」状态；`wx-config` 接口可验证后端是否读到配置。
- **流式回答不逐字显示**：基础库过旧 → 自动降级为整体返回（功能可用、体验略差），或升级微信开发者工具/真机微信版本。
- **数据库多列 not found**：启动日志里 `app/database.py` 会自动执行 ALTER 补齐新列（如 `users.wechat_openid`），若未执行请检查启动日志报错。
- **案例/专家管理入口不显示**：需在「我的」页将当前账号角色设置/分配为 `expert` 或 `admin`（管理端 `用户管理` 可改角色，或直接改数据库 `users.role`）。