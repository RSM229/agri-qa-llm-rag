# G-001–G-015 修复与升级说明

代码修复保留了原工作区修改。2026-10-29 已按用户授权完成真实数据库迁移、部署和凭据轮换，详见 [部署记录](deployment-global-20261029.md)。

| ID | 实施内容 | 验证范围 |
| --- | --- | --- |
| G-001 | JWT 密钥必填且至少 32 字符，拒绝原占位密钥；MySQL 拒绝空值、弱口令及 root 业务账号；Compose 必填凭据且 root 密码必须独立 | 配置回归、Compose 配置解析 |
| G-002 | 使用 SQLAlchemy URL.create，保留 pool_pre_ping | 特殊字符密码回归 |
| G-003 | 应用启动不执行 DDL；独立 001/002/003 版本迁移，MySQL advisory lock / SQLite OS 文件锁串行化，已完成版本跳过 | 临时库及真实 MySQL 迁移、重复迁移均通过 |
| G-004 | /api/health 与 /api/health/live 提供存活；/api/health/ready 实时查询 DB、迁移版本、Ollama 模型清单及 RAG 缓存状态，失败 503 | 模拟依赖故障；模型清单存在不等于完成一次真实推理 |
| G-005 | 匿名接口仅最小状态；/api/health/details 限管理员，缓存 30 秒；索引复用检索缓存 | 鉴权与缓存回归；ASR/TTS 为独立能力诊断，不阻塞文本服务就绪 |
| G-006 | 收藏业务唯一约束并发重复返回已有记录；知识历史唯一约束、条件版本更新、409 冲突；前端提交 expected_version | 临时库唯一约束与旧版本更新回归 |
| G-007 | USER 10001；移除源码挂载，仅挂数据和只读模型；HF 缓存移到非 root 家目录；后端端口限 localhost；禁提权和 drop capabilities | Compose 与真实容器非 root、挂载和端口均已验证 |
| G-008 | 会话、消息、收藏复合索引；保留消息 coalesce 语义 | SQLite EXPLAIN 检查过滤索引；消息仍可能需要临时排序，MySQL 需实库 EXPLAIN |
| G-009 | 所有 SQLAlchemy JSON 默认值改为 list/dict 工厂；明确 JSON 整体赋值，嵌套原地改动需重新赋值或 flag_modified | 默认引用隔离回归 |
| G-010 | 流式完成/失败落库使用独立短 Session，每次关闭和回滚 | 模拟 FastAPI 0.109 依赖提前清理 |
| G-011 | 普通及流式问答历史转为字典后关闭 Session，再检索和推理 | 推理入口检查无活动事务 |
| G-012 | 文件回放校验有效元数据，no-store；会话、账号、消息及单文件删除写持久清理队列；物理清理失败保留重试 | 原链接 404、失败重试回归；不能撤回用户已下载的内容 |
| G-013 | 普通问答模型异常与保存异常分开；数据库失败回滚且不二次写兜底；流式数据库异常不触发模型失败补写 | 注入落库故障检查保存次数 |
| G-014 | 短事务通过 task_token 领取续诊，30 分钟租期；复制输入后释放连接；最终条件更新校验令牌及未复核状态，与消息同事务提交；专家复核清除令牌 | 推理无事务及过期结果不得覆盖专家结果回归 |
| G-015 | 显式挂载并注入粤语、客家话原始模型和 INT8 路径 | 本机原始模型 config.json/model.safetensors、INT8 model.bin 存在；各语种真实音频识别仍待容器验证 |

## 部署升级

1. 先备份 MySQL 与 `backend/uploads`、向量库。停止旧后端，避免旧代码在迁移时继续写入。
2. 参照项目根 `.env.compose.example`，在项目根 `.env` 配置 `MYSQL_USER`（非 root）、`MYSQL_PASSWORD`、独立的 `MYSQL_ROOT_PASSWORD` 和随机 `SECRET_KEY`。每个密钥独立生成，例如 `python -c "import secrets; print(secrets.token_urlsafe(48))"`。Compose 以根 `.env` 为准覆盖 `backend/.env` 的部署凭据；本机直接运行则配置 `backend/.env`。
3. 已有 MySQL 卷不会根据环境变量自动修改账号密码。需先在数据库中创建/更新相应业务账号和授权，保留原数据库数据；不要删除 mysql_data 卷。改 JWT 密钥会使原 token 失效。
4. `docker compose build backend frontend`，再 `docker compose up -d mysql`。
5. `docker compose run --rm --no-deps backend python -m app.migrations`。迁移遇到历史重复收藏或历史版本时会中止并指出表名，保留数据；确认合并策略、处理重复记录后重跑。DDL 有部分已完成时可重跑，版本只在该阶段完成后登记。
6. 上传从旧源码绑定目录改成 `backend_uploads` 命名卷，须在启动新服务前复制旧文件：`docker compose run --rm --no-deps -v ./backend/uploads:/legacy-uploads:ro --entrypoint sh backend -ec "cp -R /legacy-uploads/. /app/uploads/"`。不要用空卷替代已有上传文件。
7. 确认 vector_store 对 UID 10001 可读写（知识库重建需要写入），image_model、ASR 和 HF 缓存可读。该版本不再通过源码挂载读取权重；图像模型单独只读挂载。
8. `docker compose up -d backend frontend`。使用 `/api/health/ready` 判断文本问答就绪；管理员使用 `/api/health/details` 查看诊断。`/api/health` 兼容存活探针，不再返回内部配置。
9. `docker compose exec backend python -m scripts.check_asr` 校验挂载文件；使用同一目录挂载的真实样本分别执行 `python -m scripts.check_asr --dialect yue --audio /path/sample.wav` 和 `--dialect hakka`、`--dialect mandarin`，确认各语种真推理。直接在宿主机运行时，`LOCAL_ASR_ROOT` 应指向本机 `WSYue-ASR` 或留空，不能沿用容器的 `/opt/wsyue-asr`。
10. 定期执行 `docker compose exec backend python -m scripts.cleanup_files` 重试物理清理。当前删除会即时尝试，失败任务持久保留。升级前已产生的孤儿文件不在新队列内，应另行核对元数据后清理。

本地 SQLite 调试同样需先在 backend 目录执行 `python -m app.migrations`，再启动 uvicorn。

## API 兼容变化

知识 PUT 请求现在必须提交 `expected_version`；恢复版本请求须使用 `?expected_version=N`。网页端已同步。其他客户端须携带用户读取到的当前版本，409 后重新拉取，不能自动覆盖重试。

续诊任务在进程崩溃后保留领取状态，30 分钟后可重新领取；更早领取的旧任务即使恢复，也无法通过令牌条件覆盖新任务结果。

## 验证结果

- 相关后端回归：93 passed（含新增 16 项 G 系列回归），使用临时 SQLite 和模拟模型。
- 前端 `npm run build`：类型检查和生产构建通过，存在依赖弃用及包体积提示。
- `docker compose config --quiet`：通过，凭据使用临时检查值，没有改写真实 .env。
- `git diff --check`：本次涉及的文件通过。
- ASR 文件自检：使用正确宿主路径覆盖后，粤语、客家话原始模型和 INT8 模型均通过。

真实 MySQL 迁移、执行计划、增量镜像构建及非 root 目录权限已在正式容器验证，详见 [部署记录](deployment-global-20261029.md)。各语种 ASR 真实音频推理仍未执行。
