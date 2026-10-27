# 图像三级标注体系定义

图像标注字段固定为 `作物(crop)` + `病虫害名称(disease)` + `验证程度(verification)`,即"作物+病虫害名称+验证程度"三级标注体系。

## 验证程度(verification)取值

| 等级 | 取值 | 含义 | 来源 | 对标注人的要求 |
|------|------|------|------|----------------|
| L1 | `1` | 农技人员标注 | 标签由基层农技人员依据田间经验与实地观察给出 | 具有植保基础知识,能区分常见病虫害 |
| L2 | `2` | 专家复核 | 已通过省级农科院/高校植保专家复核确认 | 作物保护领域专家,一人一票复核通过方可升为 L2 |

> 说明:公开数据集(PlantVillage / PlantDoc / IP102)自带类别标签,入库时默认记为 `L1`(机构/来源审查级),若经我方专家复核通过再升级为 `L2`;意义不明确或来源存疑的类别标记为 `0`(待人工裁定),禁止直接入库。

## 标签填写规范

- `crop`:作物名,统一使用 `labels/crop_disease_kb.yaml` 词汇表中的标准名。
- `disease`:病虫害名,优先使用词汇表标准名;若为新变化,填写俗名并在 `note` 字段注明,由农技人员/专家裁定后补录词表。
- 每张图的完整记录(JSONL 一行):

```json
{
  "image_id": "gd_rice_blast_0001",
  "image_path": "images/collections/gd/ce1/rice_blast/IMG_0001.jpg",
  "crop": "水稻",
  "disease": "稻瘟病",
  "verification": 1,
  "annotator": "XX县农技站-张三",
  "reviewer": "(待专家)",
  "verified_at": null,
  "source_dataset": "gd_collection",
  "note": ""
}
```

## 流转规则

1. 农技人员拍照/采集 → 填写 L1 标签(标注表模板见 `images/manifests/样板` 或 `import_folder_images.py` 生成)；
2. 汇总至 `datasets/images/manifests/*_manifest.jsonl`；
3. 专家在 `reviewer` 字段签章并填写 `verified_at`，将 `verification` 升级为 `2`；
4. `verification=2` 的记录作为训练/测试集的金标准；`verification=1` 仅作候选集。