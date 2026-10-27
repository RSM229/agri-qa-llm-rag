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
- **LLM 回答准确率(可选)**:`--llm-sample N` 时调用 DeepSeek 作答(需配置 API Key)。

```bash
python -m evaluation.qa_eval --sample 200
python -m evaluation.qa_eval --llm-sample 30
```

### 2. 图像识别 `image_eval.py`
基于 **MobileNetV3-small** 迁移学习,用 PlantVillage + PlantDoc 的 L1 标注样本训练/测试。
- 类别:crop+disease 组合(样本 ≥120 的类)
- 指标:总体准确率、各类准确率、平均推理延迟
- 自动 80/20 分层划分

```bash
python -m evaluation.image_eval --epochs 4 --max-per-class 400
```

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
