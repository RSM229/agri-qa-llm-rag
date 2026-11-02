# 批次3上线记录（2026-10-29）

已按用户“上线”授权，在本机Docker Desktop的rag项目部署。

- 正式HTTPS入口：https://desktop-7dt3at7.taila3096e.ts.net
- 本机网页：http://localhost:8080
- 新镜像：rag-backend:batch3-20261029-152011、rag-frontend:batch3-20261029-152011，同时更新latest。
- 旧镜像保留：rag-backend:pre-batch3-20261029-152011、rag-frontend:pre-batch3-20261029-152011。
- 私有备份：backups/batch3-20261029-152011/，包含停机后database-final.sql、uploads-final.tar、vector-store-final.tar、原配置和源码快照；已被Git忽略，不在文档中披露凭据。

前端生产构建和后端新镜像路由导入验证通过。构建复用当前运行镜像的依赖层，源码以构建时工作区快照为准。保留MySQL数据卷，未更换凭据、未清空数据库。

停止旧后端写入后完成最终备份，执行python -m app.migrations，再切换前后端。真实MySQL已登记005_chat_turns，迁移再次执行通过；原001～006各功能迁移标识保留。

## 正式入口验证

- 前后端已运行，MySQL和后端healthy，/api/health/ready返回200。
- HTTPS证书、邀请注册、匿名错误一致性、普通用户权限、登出及密码变更撤销令牌通过。
- 真实RAG检索返回3条结果，索引7927片段。
- 真实普通文字问答和SSE问答完成并持久化。
- 同一request_id重放保持消息ID和记录数量；未授权模型403；历史游标页无重复。
- 合法PNG上传、所有者认证回放、删除后404通过。
- 所有验证临时账号及其会话、消息、图片已清理。
- 原业务记录ID和原上传/向量库文件SHA256核对保存在integrity-results.json。

旧冒烟脚本的损坏PNG触发422、未认证访问私有图片返回404，更新夹具及访问认证后整套验证通过。

## 限制

粤语ASR启动预热状态为unavailable，报告“模型未加载（缺funasr或模型目录不存在）”；本次未修复或宣称语音功能通过。未执行持续负载测试；关闭上游HTTP连接不等同于已证明Ollama实际计算立即停止。

升级回滚需先停止写入，再切回保留镜像；新表列为增量结构，不要自动删表或清空卷。若需恢复数据，应使用备份与对应原配置并核对上线后新增业务，避免覆盖新数据。


## 2026-10-30 收尾复查

历史上线与完整性验证已完成；当天复查发现Docker Desktop引擎未运行，Linux引擎命名管道不存在，com.docker.service停止。尝试从D:/Docker/Program/Docker Desktop.exe及docker desktop start启动未恢复；Start-Service被Windows服务权限拒绝。当前无法确认站点在线，需本机用户启动Docker Desktop（必要时管理员权限），引擎就绪后运行docker compose -p rag up -d --no-build。本次未更改镜像、数据库或数据卷。


### 2026-10-30 已恢复

用户继续后复查Docker引擎已运行，现有前后端及MySQL已自动启动，后端和MySQLhealthy。本地8080与公网HTTPS首页、/api/health/ready均返回200；真实数据库SELECT 1及005_chat_turns迁移记录核对通过。未重建或覆盖期间其他任务更新的镜像，未重复迁移或改动业务数据。此前引擎停止的阻碍已解除。
