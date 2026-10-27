# 农业知识数据集构建工程(广东特色作物)

面向"基于大模型与RAG的农产品病虫害智能问答系统"的数据中台。数据来源:

- 公开数据集:PlantVillage、PlantDoc、IP102(GitHub cow-ai/ip102)
- 专业机构:中国农科院植保所、中国热带农业科学院、广东省农业农村厅(病虫情报系列)
- 协作采集:广东省农科院、地方农技站(图像标注、语音录音)
- 服务机构:全国农技中心、农业农村部、中央气象台(文本)

## 一、图像数据(crop + disease + verification 三级标注)

| 来源 | 规模 | 说明 |
|------|------|------|
| PlantVillage | 20,638 | 番茄/辣椒/马铃薯,机构级 L1 |
| PlantDoc | 2,572 | 田间实拍,8 类待裁定(L0) |
| IP102 | 75,222 | 官方 xpwu95/IP102,102 类害虫(水稻14/柑橘17/芒果8/葡萄10/小麦9…),经 `ip102_classes_cn.json` 映射并入,verification=0 待复核 |
| 广东采集(gd_collection) | 0(待采集) | 柑橘/荔枝/香蕉/水稻,农技人员标注 L1 → 专家复核 L2;细分任务见 `images/collections/GD_采集细分清单.md` |

- 标注体系定义:`labels/verification_levels.md`
- 标准词表:`labels/crop_disease_kb.yaml`
- 图像清单:`images/manifests/plantvillage_manifest.jsonl`、`plantdoc_manifest.jsonl`、`gd_collection_manifest.jsonl`
- 合并去重清单与覆盖报表:`images/manifests/all_manifest.jsonl`、`SUMMARY.md`
- 工具:`images/scripts/`(构建清单、导入采集照片、下载 IP102、102 类中文映射 `ip102_classes_cn.json`)
- IP102 落地流程:`download_ip102.py --kaggle`(或 `--local`) → `build_ip102_manifest.py` → `aggregate_manifests.py`
- 标注循环:`import_folder_images.py` 登记 L0 → 农技人员标 L1 → 专家复核升 L2;IP102 全程从 L0 复核起

现状:共 **98,432 张去重图像**,覆盖 **21 类作物、122 种病虫害**;IP102 以 verification=0 并入,待植保专家抽样复核中文类目后升 L1/L2。
待广东采集(柑橘黄龙病/红蜘蛛、荔枝蒂蛀虫、香蕉枯萎病、水稻稻飞虱等)注入后,将补充广东特色作物。

## 二、文本问答对

| 指标 | 现状 |
|------|------|
| 总数 | **8,233 条**(> 5,000 目标) |
| 分布 | 定义1,968 / 规律2,680 / 防治1,766 / 药剂1,511 / 趋势308 |
| 字段 | question / answer / source / type |
| 文件 | `text/qa/qa_pairs_full.jsonl`(行)、`qa_pairs_full.json`(数组) |

生成器:`text/qa/generate_qa_pairs.py`。答案均引自 `agri-wiki/raw/` 600+ 篇原始资料(科研院所、农技方案、农药信息、气象预警、病虫情报等),数值原样引用,无编造。
如需接入既有微调管线(`agri-wiki/raw/convert_to_training_data.py`),可将其输入文件 `agri-wiki/raw/qa_pairs.json` 替换为本库 `qa_pairs_full.json`。

## 三、方言语音对齐语料(粤语 / 客家话)

| 指标 | 现状 |
|------|------|
| 文本种子 | 1,120 条(粤语 560 + 客家话 560,> 500 目标) |
| 录音 | 0 条(需线下协同采集,见 `speech/README.md`) |
| 工具 | ASR 转写对齐 `speech/scripts/align_transcripts.py`、`seed_transcripts.jsonl` |

## 四、与系统对接

- RAG/微调问答文本:读 `text/qa/qa_pairs_full.json`
- 图像识别训练/评测:读 `images/manifests/*.jsonl`,以 `verification=2`(专家复核)为金标准
- 方言语音输入(ASR):接 `speech/` 对齐清单与 `WSYue-ASR/` 模型

## 复现命令(Windows PowerShell)
```powershell
# 图像清单(已生成,可反复执行)
python datasets/images/scripts/build_plantvillage_manifest.py
python datasets/images/scripts/build_plantdoc_manifest.py
python datasets/images/scripts/build_ip102_manifest.py            # IP102 中文类名 → 三级清单
python datasets/images/scripts/import_folder_images.py        # 广东采集照片放入后执行
python datasets/images/scripts/aggregate_manifests.py         # 更新覆盖报表

# 文本问答对
python datasets/text/qa/generate_qa_pairs.py

# 方言语料
python datasets/speech/scripts/generate_seed_transcripts.py
python datasets/speech/scripts/align_transcripts.py
```