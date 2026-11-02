"""Turn completed evaluation artifacts into review and data-collection queues."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def write_csv(path, rows, fields):
    with path.open('w', encoding='utf-8-sig', newline='') as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def training_pool_counts():
    """Legacy folder counts for legacy scores, NOT canonical insect training counts."""
    data = json.loads((ROOT / 'datasets/images/scripts/ip102_classes_cn.json').read_text(encoding='utf-8'))
    counts = Counter()
    crop_map = data.get('_meta', {}).get('crop_map', {})
    for class_id, info in data['classes'].items():
        crop = crop_map.get(info.get('crop', 'general'), info.get('crop', 'general'))
        label = f"{crop}|{info.get('cn', info.get('en', ''))}"
        path = ROOT / 'datasets/images/sources/ip102/classification/train' / class_id
        counts[label] += sum(1 for pattern in ('*.jpg', '*.png') for _ in path.glob(pattern))
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, help='Directory containing completed image/ and rag/ evaluations')
    parser.add_argument('--report', required=True)
    args = parser.parse_args()
    out = Path(args.root).resolve()
    image = json.loads((out / 'image/image_deployed_report.json').read_text(encoding='utf-8'))
    rag = json.loads((out / 'rag/rag_current_report.json').read_text(encoding='utf-8'))
    pool = training_pool_counts()
    actions = []
    for row in image['per_class']:
        label = row['class']
        if image.get('label_mapping') == 'legacy_folder_id_as_official_id':
            action = '先修正0/1起始编号错位并重训；本行类别名仅为历史映射'
        elif '待核实' in label:
            action = '先请植保人员核对中文映射及类间边界，再确定采集标签'
        elif pool[label] < 100:
            action = '优先采集独立真实训练图；覆盖背景、角度和虫态'
        else:
            action = '先核对混淆对与标签质量，再分别试验均衡采样/类别加权'
        actions.append({'class': label, 'test_samples': row['samples'], 'correct': row['correct'],
                        'test_errors': row['samples'] - row['correct'], 'accuracy': row['accuracy'],
                        'available_ip102_train_images': pool[label], 'label_review_required': (
                            '待核实' in label or image.get('label_mapping') == 'legacy_folder_id_as_official_id'),
                        'next_action': action, 'test_image_usage': 'review_only_do_not_add_to_training'})
    actions.sort(key=lambda row: (row['accuracy'], -row['test_errors']))
    fields = list(actions[0])
    write_csv(out / 'image_class_priorities.csv', actions, fields)
    write_csv(out / 'image_worst20.csv', actions[:20], fields)
    write_csv(out / 'image_most_errors20.csv', sorted(actions, key=lambda row: -row['test_errors'])[:20], fields)
    write_csv(out / 'image_uncovered_classes.csv', [
        {'class': label, 'next_action': '补充与训练源隔离的独立测试图；本次没有该类准确率'}
        for label in image['uncovered_classes']], ['class', 'next_action'])
    with (out / 'image/image_errors.csv').open(encoding='utf-8-sig', newline='') as source:
        errors = list(csv.DictReader(source))
    high_confidence = [row for row in errors if float(row['confidence']) >= .9]
    write_csv(out / 'image_high_confidence_errors.csv', high_confidence, list(errors[0]) if errors else [
        'image_path', 'true_class', 'predicted_class', 'correct', 'confidence',
        'true_class_probability', 'top3_classes', 'split', 'usage'])
    with (out / 'image/image_confusions.csv').open(encoding='utf-8-sig', newline='') as source:
        confusions = list(csv.DictReader(source))
    labels = json.loads((ROOT / 'backend/data/image_model/labels.json').read_text(encoding='utf-8'))
    subset = json.loads((ROOT / 'outputs/image-eval-20261029/image_report_epochs4_87.83.json').read_text(encoding='utf-8'))
    subset_classes = {row['class'] for row in subset['per_class']}
    covered = {row['class'] for row in image['per_class']}
    overlap = {'subset': len(subset_classes), 'subset_in_deployed117': len(subset_classes & set(labels)),
               'subset_in_ip102_covered101': len(subset_classes & covered)}
    (out / 'class_overlap.json').write_text(json.dumps(overlap, ensure_ascii=False, indent=2), encoding='utf-8')
    raw, production = (rag['summary']['profiles'][name] for name in ('retrieval_top5', 'production_context'))
    lines = [
        '# 指标提升第一阶段：实测基线与补数据清单（2026-10-30）', '',
        '本阶段完成基线评测与数据任务导出，并修正IP102编号读取；用户确认后已另启修正映射重训，训练结果另行评测，当前部署权重未替换。未修改知识正文、检索参数或测试集。', '',
        '首要阻断：IP102目录0..101，官方类别表1..102，旧加载器漏掉目录0并错配其余类别名。下列旧权重分数仅表示历史映射下的一致性，不能证明中文虫种识别准确率。须先核对标签、按修正映射重训，再建立新基线；不得直接重命名部署标签来宣称修复。详见ip102_mapping_audit.csv。', '',
        '## 实测结果', '',
        '| 对象 | 范围 | 结果 |', '|---|---|---|',
        f"| 实际部署图像模型 | IP102 test {image['eval_samples']:,}张，{image['covered_classes']}/{image['model_classes']}类 | micro {image['micro_accuracy']}%，macro {image['macro_accuracy']}% |",
        f"| 当前索引检索，原始片段 | 117条自然问题，{rag['summary']['index_chunks']:,}块 | hit@1/3/5={raw['hit@1']}/{raw['hit@3']}/{raw['hit@5']}% |",
        f"| 生产可见上下文 | 实际相关度准入与截断 | hit@1/3={production['hit@1']}/{production['hit@3']}%；keyword@1/3={production['keyword@1']}/{production['keyword@3']}% |", '',
        '`keyword@k`沿用历史“两项答案关键词同时出现在一个片段”的启发式，不是生成回答准确率，也不能证明语义支持。生产上下文指标在拒答门槛之前测量，拒答另行统计。未调用生成模型。', '',
        '本次图像与RAG评测并发运行，时延受CPU调度和IO竞争影响，只作运行记录，不与历史时延作严格性能对照。', '',
        f"生成前证据规则会拒答 {rag['summary']['abstention_count']} 条；须人工区分正确拒答、过严规则和标注问题。", '',
        f"权重SHA256：`{image['model_sha256']}`。索引代：`{Path(rag['summary']['index_generation']).name}`。", '',
        f"实际配置：hybrid={rag['summary']['hybrid_enabled']}，rerank={rag['summary']['production_rerank']}，top_k={rag['summary']['production_top_k']}，min_cosine={rag['summary']['production_min_cosine']}，单片段可见字符上限={rag['summary']['visible_chars']}。", '',
        '## 口径修正', '',
        f"13类临时模型类别中，{overlap['subset_in_deployed117']}/{overlap['subset']}类在部署117类标签内；与本次IP102可测101类重叠为{overlap['subset_in_ip102_covered101']}。不能写成“13类与部署117类零重叠”。临时模型86.41%仍不能代表部署权重或为未覆盖类别背书。", '',
        'macro使各类等权，micro反映本测试集样本分布；两者都需要报告，都不能自动代表田间泛化性能。', '',
        '## 分类优先复核的20类', '',
        '训练池数量沿用旧映射对应目录，仅用于复现旧评测，不能视为该中文虫种的正确训练图数；正确对应关系见ip102_mapping_audit.csv。测试图数量也不等于训练用量。', '',
        '| 类别 | 测试数 | 正确率 | 可用IP102训练图 | 优先处理 |', '|---|---:|---:|---:|---|']
    lines.extend(f"| {row['class'].replace('|', ' / ')} | {row['test_samples']} | {row['accuracy']}% | {row['available_ip102_train_images']} | {row['next_action']} |" for row in actions[:20])
    lines += ['', '## 最常见的混淆对', '', '| 真实类别 | 预测类别 | 错误数 |', '|---|---|---:|']
    lines.extend(f"| {row['true_class'].replace('|', ' / ')} | {row['predicted_class'].replace('|', ' / ')} | {row['errors']} |" for row in confusions[:15])
    lines += ['', f'置信度≥0.9的误分图共{len(high_confidence)}张，已单独导出；高置信错误是复核线索，不证明真值标签一定错误。', '',
              '## RAG失败题复核', '', '| 自动分诊类别（待人工确认） | 数量 |', '|---|---:|']
    lines.extend(f"| {name} | {count} |" for name, count in rag['summary']['review_categories'].items())
    lines += ['', '先复核“top1不命中、top3命中”的排序题；再检查片段切分、生产截断、证据策略及来源标注。未命中人工指定来源不必然表示没有可用答案，关键词未覆盖也不必然表示答案不可得。不得根据这份回归集直接重写答案、改标注来追求分数。', '',
              '## 下一轮数据任务', '',
              '1. 按image_worst20.csv核查类别映射与混淆边界，区分训练池不足、错标和真实域差异；再决定每类新采集的训练图数量。',
              '2. image_errors.csv中的IP102测试图只用于诊断；新增训练图须来自独立采集，不能回流测试样本。未覆盖16类另建来源隔离测试集。',
              '3. YOLO优先针对5～10个高频类别建立人工框标注试验集与独立测试集；现有GradCAM伪框不能当作检测真值。',
              '4. 类别加权与均衡采样分别做消融，保持同一数据划分；只有新权重在独立测试上实际改善，才更新部署模型。', '',
              '## 产物', '', f'完整结果目录：`{out.relative_to(ROOT).as_posix()}`。分类包含逐图预测、误分样本、混淆计数、最差20类/错误数最多20类及未覆盖类；RAG包含逐题片段与分诊CSV。']
    report = Path(args.report).resolve()
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'report': str(report), 'image_errors': len(errors), 'high_confidence_errors': len(high_confidence),
                      'worst_class': actions[0], 'class_overlap': overlap}, ensure_ascii=False), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
