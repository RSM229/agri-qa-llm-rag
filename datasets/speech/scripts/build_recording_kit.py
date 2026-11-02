#!/usr/bin/env python3
"""生成方言录音任务包(分人分包 + 朗读卡 + 台账 CSV)。

背景(2026-10-28):
  seed_transcripts.jsonl 的 1120 条是「百科公文陈述句」,且只有 263 个唯一问句
  (粤/客各 560 条 -> 重复率约 53%)。直接当朗读稿会带来两个问题:
    1) 语料分布与线上真实问诊不一致,录出来的 CER 不能代表系统能力;
    2) 重复句按条计入样本,会把 CER 均值稀释。
  因此本脚本不直接发 1120 条,而是重新组包为三档语料:

    A_TERM  术语短句   —— 病名/药名(取自 local_asr 热词表),练专名发音
    B_ASK   情景提问   —— 作物×症状 情景卡,让母语者用自己的话说出问诊问题;
                          不用 seed 的 source_question —— 实测 263 个唯一问句中
                          113 条带书名号/年份/期号(如"《…第16期》的监测数据如何?"),
                          是机器模板句,农户不会这么问,直接当稿会污染分布
    C_NUM   数字剂量   —— 从 seed 正文里切出的含数字+单位子句,练数字读音

  参考文本不在此处伪造:方言说法由母语者在录音后填写 / 由 ASR 出稿再人工复核。
  详见 datasets/speech/采集执行手册.md。

用法:
  # pilot:每方言 60 条,3 位说话人各 20 条
  python datasets/speech/scripts/build_recording_kit.py --pilot

  # 全量:每方言 250 条
  python datasets/speech/scripts/build_recording_kit.py --per-dialect 250 --speakers 4
"""
import argparse
import csv
import json
import os
import random
import re
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SPEECH_DIR = os.path.abspath(os.path.join(HERE, ".."))
PROJECT_ROOT = os.path.abspath(os.path.join(SPEECH_DIR, "..", ".."))
SEED = os.path.join(SPEECH_DIR, "seed_transcripts.jsonl")

# 与 backend/app/services/ai/local_asr.py 的 _AGRICULTURE_HOTWORDS 保持一致
TERMS = [
    "草地贪夜蛾", "稻纵卷叶螟", "稻飞虱", "白背飞虱", "褐飞虱",
    "稻瘟病", "小麦条锈病", "白叶枯病", "纹枯病", "赤霉病",
    "玉米螟", "二化螟", "棉铃虫", "菜青虫", "小菜蛾", "蚜虫", "红蜘蛛",
    "氟啶虫胺腈", "呋虫胺", "氯虫苯甲酰胺", "吡虫啉", "阿维菌素",
    "杀虫剂", "杀菌剂", "除草剂", "绿色防控", "统防统治",
    "虫口夺粮", "植物检疫", "有害生物", "抗药性", "测土配方", "轮作",
]

# A 类提问模板:不写方言(粤/客共用),只给"要表达的意思",由母语者自然说出。
# 病虫害名 -> 可以指着叶子问;药剂/措施类 -> 只能"提一下",否则指导语不通。
TERM_TEMPLATES_PEST = [
    "请用你的方言念出这个名称,再补一句「这个我们这边叫作……」:{term}",
    "用方言跟邻田的人提一下这个词:{term}",
    "用方言指着一片叶子问:这个是不是{term}?",
]
TERM_TEMPLATES_MEASURE = [
    "请用你的方言念出这个名称,再补一句「这个我们这边叫作……」:{term}",
    "用方言跟邻田的人提一下这个词:{term}",
    "用方言问农技员:现在讲{term},具体要怎么做?",
]
MEASURES = {
    "杀虫剂", "杀菌剂", "除草剂", "绿色防控", "统防统治",
    "虫口夺粮", "植物检疫", "有害生物", "抗药性", "测土配方", "轮作",
}

# B 类情景卡:作物 × 该作物真实会出现的症状 × 意图。只给情景,不给答案、不给方言文本。
# 症状必须与作物器官匹配(菜心没有"果实"、茶树没有"果穗"),否则情景一眼假。
CROP_SYMPTOMS = {
    "水稻": ["叶子上有褐色斑点,慢慢扩大", "叶片发黄、卷起来", "叶背密密麻麻的小虫",
             "秧苗成片枯死", "穗子发黑、灌浆不实"],
    "玉米": ["芯叶被咬得全是虫孔", "叶背密密麻麻的小虫", "茎秆倒伏",
             "果穗上长了一层霉"],
    "柑橘": ["叶片发黄、卷起来", "叶背密密麻麻的小虫", "果实表面长了一层霉",
             "树干流胶、树势变弱"],
    "菜心": ["叶片上有褐色斑点", "叶片发黄、卷起来", "叶背密密麻麻的小虫",
             "菜心烂了、有臭味"],
    "花生": ["叶片上有褐色斑点", "根发黑、拔起来有臭味", "荚果烂在地里",
             "苗期成片枯死"],
    "小麦": ["叶片上有黄色条斑", "穗子发白、不结实", "根部发黑",
             "成片倒伏"],
    "荔枝": ["新叶卷曲、上面有虫", "果实表面有霉层", "树干有虫孔和木屑",
             "落果严重"],
    "茶叶": ["新叶发黄、有斑点", "叶背有小虫", "嫩芽被咬坏", "成片落叶"],
    "马铃薯": ["叶片有褐色斑点", "薯块发黑腐烂", "植株突然萎蔫",
               "薯块表面有霉"],
}
INTENTS = [
    "这到底是什么病、什么虫?(问是什么)",
    "要不要打药、打什么药?(问怎么办)",
    "会不会传到旁边那块地?(问会不会蔓延)",
]

# 只认「用药剂量」类单位,不收"20天/3次"这类时间频次——那不是 ASR 的剂量难点
UNIT_RE = re.compile(r"(\d+(?:\.\d+)?\s*(?:%|％|毫升|克|公斤|千克|倍|亩|公顷))")
# 必须是施药场景,否则切出来的是"移栽期推迟20天"这种与剂量无关的残句
DOSE_ANCHOR = re.compile(r"(亩|兑水|倍液|喷雾|喷施|施用|用药|拌种|浸种)")
# 新闻/公文句黑名单(靠"含药剂字"过滤太严,缩节胺、多菌灵都不含"药/剂")
BAD_WORDS = ("通知", "指导意见", "方案", "专刊", "专区", "会议", "面积",
             "产量", "同比", "亿元", "亩产", "示范区", "试验站")
CLAUSE_SPLIT = re.compile(r"[，。；、,;]")
# 公文连接词/连词开头的子句朗读不自然,剔除(切句后常见残句)
BAD_PREFIX = ("一是", "二是", "三是", "四是", "同时", "另外", "此外", "因此",
              "其中", "并且", "并应", "以及", "或", "可", "并", "如", "若",
              "则", "且", "但", "而", "其", "该", "此", "也", "还", "再",
              "对", "在", "与", "和", "较", "宜", "应", "需")


def load_seed():
    rows = []
    with open(SEED, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def num_clauses(rows, limit=200):
    """从正文里切出含「数字+单位」的短子句,作为 C 类朗读句(不改写数字)。

    长度限制 8~30 字、剔除公文连接词开头,保证母语者能一口气念完。
    """
    cand, seen = [], set()
    for r in rows:
        for c in CLAUSE_SPLIT.split(r.get("zh_text") or ""):
            c = c.strip(" 《》\"'()（）")
            if not (8 <= len(c) <= 30):
                continue
            if c.startswith(BAD_PREFIX):
                continue
            if not UNIT_RE.search(c):
                continue
            if not DOSE_ANCHOR.search(c):
                continue
            if any(w in c for w in BAD_WORDS):
                continue
            if re.search(r"[A-Za-z]{3,}", c):  # 含英文/编号的子句不朗读
                continue
            if c in seen:
                continue
            seen.add(c)
            cand.append(c)
    random.Random(42).shuffle(cand)
    return cand[:limit]


def build_tasks(per_dialect, speakers, seed=42, dialects=("yue", "hakka")):
    rows = load_seed()
    nums = num_clauses(rows)
    if len(nums) < 5:
        raise SystemExit(f"可用数量子句仅 {len(nums)} 条,不足以组包")

    # 三档配比 A40% / B45% / C15%
    n_a = round(per_dialect * 0.40)
    n_b = round(per_dialect * 0.45)
    n_c = per_dialect - n_a - n_b
    rng = random.Random(seed)
    terms = rng.sample(TERMS, min(n_a, len(TERMS)))
    while len(terms) < n_a:  # 术语不够时允许重复,但换模板
        terms.extend(TERMS[: n_a - len(terms)])
    scenes = [f"情景:{c}地里,{s}。用方言打电话问农技员 —— {i}"
              for c, syms in CROP_SYMPTOMS.items() for s in syms for i in INTENTS]
    while len(scenes) < n_b:  # 条数超过情景池时循环补齐(极端配置才会触发)
        scenes = scenes + scenes
    scenes = rng.sample(scenes, n_b)
    num_pool = rng.sample(nums, min(n_c, len(nums)))
    if n_c > len(nums):
        # 剂量句池有限,宁可按实际条数生成,也不要同方言内重复同一条
        print(f"[warn] 可用剂量句仅 {len(nums)} 条,C 类按 {len(nums)} 条生成")

    per_speaker = {d: [] for d in dialects}
    for dialect in dialects:
        items = []
        for i, t in enumerate(terms):
            tpl = TERM_TEMPLATES_MEASURE if t in MEASURES else TERM_TEMPLATES_PEST
            items.append({
                "track": "A_TERM",
                "prompt": tpl[i % len(tpl)].format(term=t),
                "expect": t,
                "ref_hint": t,
                "hint_s": "3~6",
            })
        for prompt in scenes:
            items.append({
                "track": "B_ASK",
                "prompt": prompt,
                "expect": "",
                "ref_hint": "",
                "hint_s": "8~20",
            })
        for c in num_pool:
            items.append({
                "track": "C_NUM",
                "prompt": "用你的方言把这句话说一遍,数字要念清楚:" + c,
                "expect": "",
                "ref_hint": c,
                "hint_s": "6~12",
            })
        rng.shuffle(items)
        # 轮转分给各说话人,保证每人三档都有、总量均衡
        buckets = [[] for _ in range(speakers)]
        for idx, it in enumerate(items):
            buckets[idx % speakers].append(it)
        for si, b in enumerate(buckets, start=1):
            for k, it in enumerate(b, start=1):
                # id 必须全局唯一(含说话人序号),否则不同说话人同名文件会被质检判重
                tid = f"{dialect}_s{si}_{it['track'][0]}{k:03d}"
                it2 = dict(it)
                it2.update({
                    "task_id": tid,
                    "dialect": dialect,
                    "speaker": f"{dialect}_spk{si}",
                    "audio_file": f"recordings/{dialect}/{dialect}_spk{si}/{tid}.m4a",
                })
                per_speaker[dialect].append(it2)
    return per_speaker


def write_kit(out_dir, per_speaker, meta):
    os.makedirs(out_dir, exist_ok=True)
    tasks = [t for group in per_speaker.values() for t in group]
    cols = ["task_id", "dialect", "speaker", "track", "prompt", "expect",
            "ref_hint", "hint_s", "audio_file", "dialect_text", "note", "status"]
    csv_path = os.path.join(out_dir, "tasks.csv")
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for t in tasks:
            row = dict(t)
            row.setdefault("dialect_text", "")
            row.setdefault("note", "")
            row["status"] = "todo"
            w.writerow(row)

    # 每位说话人一张朗读卡(纯文本,手机可直接看)
    by_spk = {}
    for t in tasks:
        by_spk.setdefault(t["speaker"], []).append(t)
    for spk, items in sorted(by_spk.items()):
        path = os.path.join(out_dir, f"card_{spk}.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"录音朗读卡 · {spk} · 共 {len(items)} 条\n")
            f.write("=" * 46 + "\n")
            f.write("每条只录一遍,念完停 1 秒;文件名不要改。\n")
            f.write("B 类不要照念,用自己平时说话的方式讲。\n\n")
            for i, t in enumerate(items, start=1):
                f.write(f"[{i}/{len(items)}] {t['task_id']}  ({t['hint_s']} 秒)\n")
                f.write(f"{t['prompt']}\n\n")

    # 说话人台账模板:姓名/方言点/同意书是合规与论文附录的必需项,先留空给人填
    spk_cols = ["speaker_id", "姓名", "方言点(县/镇/村)", "年龄段", "性别",
                "录音日期", "是否签署知情同意书", "联系方式", "备注"]
    spk_ids = sorted({t["speaker"] for t in tasks})
    with open(os.path.join(out_dir, "speakers.csv"), "w",
              encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=spk_cols)
        w.writeheader()
        for sid in spk_ids:
            w.writerow({"speaker_id": sid, "是否签署知情同意书": "否"})

    with open(os.path.join(out_dir, "kit.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    readme = os.path.join(out_dir, "发给合作者.txt")
    with open(readme, "w", encoding="utf-8") as f:
        f.write(
            "方言录音说明(麻烦照着做,共 3 步)\n"
            "1. 打开 card_<你的编号>.txt,按顺序一条一条录。手机自带录音机即可,\n"
            "   安静房间,手机离嘴 30~50cm,不要贴太近(会喷麦)。\n"
            "2. 一条录一个文件,文件名用卡片上的编号(如 yue_A001),存成 m4a 或 wav。\n"
            "3. 录完把整个文件夹压缩发回。中途念错就重录这一条,不用删整批。\n\n"
            "注意:\n"
            "· A 类念名称;C 类念整句,数字要念清楚;两类都请用方言口音念。\n"
            "· B 类是「你想问什么」,请用你自己平时的话说,不要照字念。\n"
            "· 只录你的声音,不要放背景音乐或电视。\n"
            "· 录音仅用于本项目语音识别研究,不会公开,可随时要求删除。\n"
        )
    return csv_path, tasks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-dialect", type=int, default=60,
                    help="每方言条数(pilot 建议 60,正式 250)")
    ap.add_argument("--speakers", type=int, default=3, help="每方言说话人数")
    ap.add_argument("--out", default="", help="输出目录,默认 kits/<日期>-<条数>")
    ap.add_argument("--pilot", action="store_true", help="等价于 --per-dialect 60 --speakers 3")
    ap.add_argument("--dialects", default="yue,hakka",
                    help="逗号分隔,如 yue 只出粤语包(客家话暂停期用)")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    if args.pilot:
        args.per_dialect, args.speakers = 60, 3
    dialects = [d.strip() for d in args.dialects.split(",") if d.strip()]
    bad = [d for d in dialects if d not in ("yue", "hakka")]
    if bad:
        raise SystemExit(f"未知方言 {bad},只支持 yue / hakka")

    out_dir = args.out or os.path.join(
        SPEECH_DIR, "kits", f"kit-{args.per_dialect}x2")
    per_spk = build_tasks(args.per_dialect, args.speakers, args.seed, tuple(dialects))
    tasks = [t for group in per_spk.values() for t in group]
    meta = {
        "generated_by": "build_recording_kit.py",
        "per_dialect": args.per_dialect,
        "speakers_per_dialect": args.speakers,
        "dialects": dialects,
        "seed": args.seed,
        "total": len(tasks),
        "by_dialect": dict(Counter(t["dialect"] for t in tasks)),
        "by_track": dict(Counter(t["track"] for t in tasks)),
        "note": "参考文本由母语者录音后填写,本包不含方言文本",
    }
    csv_path, _ = write_kit(out_dir, per_spk, meta)
    print(f"[kit] 共 {len(tasks)} 条任务 -> {out_dir}")
    print(f"[kit] 台账: {csv_path}")
    print(f"[kit] 分档: {meta['by_track']}")
    print(f"[kit] 分人: {sorted(set(t['speaker'] for t in tasks))}")


if __name__ == "__main__":
    main()
