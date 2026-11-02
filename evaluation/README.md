# P2 评测体系

对《AI赋农-农业病虫害智能问答系统》三个核心模块进行量化评测,对照毕设三层功能指标:

- 问答准确率 ≥ 85%
- 图像识别准确率 ≥ 80%
- 方言识别准确率 ≥ 75%(以 1-CER 计)
- 响应时间 ≤ 3s

## 一键运行

```bash
cd 项目根目录
python -m evaluation.run_all --skip-image --skip-asr   # 最快:仅 QA(离线段)
python -m evaluation.run_all                           # 全部(图像/ASR 耗时较长)
```

> 图像首次运行会下载 MobileNetV3 预训练权重;embedding 模型走本地缓存(需先构建 RAG 索引)。

## 各模块评测

### 1. QA(检索增强问答)`qa_eval.py`
- **hit@1 / hit@3 / hit@5**:用 8233 条 QA pairs,把问题送入 RAG 检索,检验正确 source 是否进入 top-k。
- **检索延迟**:衡量 RAG 检索耗时。
- **LLM 关键词覆盖率(可选)**：`--llm-sample N` 遵循本地/云端配置调用模型；失败保留在分母中，不作为语义准确率。

```bash
python -m evaluation.qa_eval --sample 200
python -m evaluation.qa_eval --llm-sample 30
```

### 2. 图像识别 `image_eval.py`
基于 **MobileNetV3-small** 迁移学习,用 PlantVillage + PlantDoc 的 L1 标注样本训练/测试。
- 类别:crop+disease 组合(样本 ≥120 的类)
- 指标:总体准确率、各类准确率、平均推理延迟
- 默认按来源隔离：PlantVillage训练、PlantDoc测试，排除跨集合相同文件和已标注同组图片
- 包含健康类；未知类单独统计拒识率，缺少独立测试来源直接报错

```bash
python -m evaluation.image_eval --epochs 4 --max-per-class 400
```

### 已部署系统端到端评测 `system_eval.py`

运行真实会话、流式聊天和图像接口；支持多轮场景，记录模型与索引、错误、引用和延迟。
通过率仅表示明确场景断言通过，不代表农业语义准确率。健康/未知田间图像需要单独人工标注。

```powershell
$env:EVAL_TOKEN = '<专用已验证测试账号令牌>'
backend/venv/Scripts/python.exe -m evaluation.system_eval --cases evaluation/cases/system_contracts.jsonl
```

`qa_generation_eval.py`的关键词模式现在只报告`keyword_coverage`，不再将其标记为准确率达标；
请求和判分失败不会从分母剔除。完整说明与图像场景格式见[修复说明](../docs/审核后三项修复说明-20261028.md)。

### 3. 方言识别(ASR)`asr_eval.py`
计算字符错误率 CER(→ 可取率 1-CER)与推理延迟。
- 后端:Taiwan-Tongues-ASR-CE(客家话)
- 语料:hakka_ttasr(开源)
- **重要**:当前真实方言录音为 0,先用开源语料评测模型能力。真实录音到达后重跑即可。

```bash
python -m evaluation.asr_eval --sample 8
```

## 输出

- 各模块独立报告:`evaluation/reports/{qa,image,asr}_report.json`
- 统一报告:`evaluation/EVALUATION_REPORT.md`(对照目标 PASS/FAIL)

## 目录

| 文件 | 作用 |
|------|------|
| `common.py` | 指标工具(CER/WER/准确率/延迟)、目标常量 |
| `qa_eval.py` | QA 检索+LLM 评测 |
| `image_eval.py` | MobileNetV3 图像识别评测 |
| `asr_eval.py` | 方言 ASR CER 评测 |
| `generate_report.py` | 合并三模块输出统一报告 |
| `run_all.py` | 一键运行入口 |
| `reports/` | 评测中间 JSON(自动生成) |
| `EVALUATION_REPORT.md` | 统一报告(自动生成) |


## 2026-10-30 修复后的验收口径

- `run_all` 在任一子进程失败时非零退出，并停止生成可能混用旧产物的统一摘要；报告生成失败也会传播退出码。
- ASR 的 `samples` 包含全部选中样本，另列 `successful_samples`、`failed_samples`、整体 `pass_rate_cer_le25`。CER/1-CER 仅描述成功样本；有推理失败时不能宣告整体达标，全部失败仍写出报告。
- 延迟摘要逐模块列出 PASS/FAIL/未验证，缺少测量不作达标结论。
- 稳定性入口必须使用专用测试账号令牌；每个并发任务创建并清理独立会话，校验 SSE 的业务完成和正文。成功率、各路径平均延迟和清理均影响退出码。
- 端到端评测用 `/api/health/details` 记录快照。该接口需要管理员权限；测试账号可通过独立的 `EVAL_RUNTIME_TOKEN` 提供管理员快照权限，业务请求仍使用 `EVAL_TOKEN`。缺少快照或清理失败不能作为成功验收。

```powershell
# 预先在本机环境设置测试令牌，不把令牌写入脚本或报告。
python -m evaluation.stability_test --concurrent 2 --rounds 2
python -m evaluation.system_eval --cases evaluation/cases/your_cases.jsonl
node tools/test_miniprogram_review_fixes.cjs
```
