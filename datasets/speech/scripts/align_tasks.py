#!/usr/bin/env python3
"""按任务台账跑 ASR 并对齐评测(新采集流程)。

与 align_transcripts.py 的区别:
  align_transcripts.py 以 seed_transcripts.jsonl 的「粤语_0001」为驱动,是旧流程;
  本脚本以 kits/<kit>/tasks.csv 的「yue_s1_A005」为驱动,按 task 的 track 决定参考文本:

    A_TERM : 参考 = ref_hint(术语本身),可直接算 CER —— 专名识别率
    C_NUM  : 参考 = ref_hint(含剂量的普通句子),可直接算 CER —— 数字/剂量识别率
    B_ASK  : 无机器参考。若台账 dialect_text 已由母语者填好,则用它算 CER 并标 gold=true;
             未填则只产出 asr_text,供人工转写,不计入 CER(不拿 ASR 自己的输出当参考)

  CER 用字符级编辑距离 / 参考长度(evaluation/common.py 同口径),不是 difflib 相似度。
  即:方言口语转写与普通话参考在字面上必然有差,所以 A/C 的 CER 只作「同条件横向对比」
  (换模型/加不加热词),不能当作对真实用户说话的绝对准确率 —— 后者要看 B 类 gold 子集。

用法:
  python datasets/speech/scripts/align_tasks.py \
      --tasks datasets/speech/kits/pilot-20261028/tasks.csv \
      --audio-dir datasets/speech/recordings --asr hakka --out datasets/speech/aligned_pilot.jsonl
"""
import argparse
import csv
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPEECH_DIR = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.abspath(os.path.join(SPEECH_DIR, "..", "..", "backend")))

AUDIO_EXT = (".wav", ".m4a", ".mp3", ".flac", ".aac", ".ogg")
# 注意:不能把 "." 当标点删 —— "2.5克"与"25克"会归一成同一个串,剂量错误就测不出来
PUNCT = re.compile(r"[\s，。；、！？：,;!?:'\"“”‘’()（）《》\-—…·]")


def norm(s):
    return PUNCT.sub("", (s or "")).lower()


def edit_distance(a, b):
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if not la:
        return lb
    if not lb:
        return la
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1,
                         prev[j - 1] + (0 if a[i - 1] == b[j - 1] else 1))
        prev = cur
    return prev[lb]


def cer(ref, hyp):
    r, h = norm(ref), norm(hyp)
    if not r:
        return None
    return round(edit_distance(r, h) / len(r), 4)


def find_audio(audio_dir, task_id):
    for dirpath, _, files in os.walk(audio_dir):
        for name in files:
            if not name.lower().endswith(AUDIO_EXT):
                continue
            if os.path.splitext(name)[0] == task_id:
                return os.path.join(dirpath, name)
    return None


def load_transcribe(asr):
    """返回 fn(path, dialect) -> text;asr=none 时返回 None。"""
    if asr == "none":
        return None
    from align_transcripts import load_sensevoice, load_hakka_pipeline  # noqa: PLC0415
    cache = {}

    def _get(dialect):
        if asr == "sensevoice":
            key = "sv"
            if key not in cache:
                cache[key] = load_sensevoice()
            return cache[key]
        key = "hakka"
        if key not in cache:
            cache[key] = load_hakka_pipeline()
            if cache[key] is None:
                raise SystemExit("[align] 客家话模型缺失,先跑 download_dialect_corpus.py --hakka-model")
        return cache[key]

    def transcribe(path, dialect):
        model = _get(dialect)
        if asr == "sensevoice":
            res = model.generate(path, language="yue", use_itn=True)
            return (res[0].get("text") or "").strip() if res else ""
        out = model(path, generate_kwargs={"language": "zh", "task": "transcribe"})
        return (out.get("text") or "").strip()

    return transcribe


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--audio-dir", default=os.path.join(SPEECH_DIR, "recordings"))
    ap.add_argument("--asr", default="none", choices=["sensevoice", "hakka", "none"])
    ap.add_argument("--out", default=os.path.join(SPEECH_DIR, "aligned_tasks.jsonl"))
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条(调试用)")
    # 仅作提示:本脚本不做训练,只产出评测/纠错素材
    ap.add_argument("--min-cer-dump", type=float, default=0.15,
                    help="CER 超过该值的条目单独列到 badcases,用于补热词/纠错表")
    args = ap.parse_args()

    with open(args.tasks, encoding="utf-8-sig") as f:
        tasks = list(csv.DictReader(f))
    if args.limit:
        tasks = tasks[: args.limit]
    print(f"[align] 任务 {len(tasks)} 条;后端 {args.asr};录音目录 {args.audio_dir}")

    transcribe = None
    if args.asr != "none":
        try:
            transcribe = load_transcribe(args.asr)
        except Exception as e:  # noqa: BLE001
            print(f"[align] 加载 ASR 失败: {e};降级为仅登记")
            transcribe = None

    rows, bad = [], []
    for i, t in enumerate(tasks, start=1):
        tid = t["task_id"]
        track = t.get("track", "")
        audio = find_audio(args.audio_dir, tid)
        row = {
            "task_id": tid,
            "dialect": t.get("dialect", ""),
            "speaker": t.get("speaker", ""),
            "track": track,
            "prompt": t.get("prompt", ""),
            "ref_hint": t.get("ref_hint", ""),
            "audio_path": os.path.relpath(audio, args.audio_dir).replace("\\", "/") if audio else "",
            "asr_backend": args.asr,
            "asr_text": "",
            "reference": "",
            "reference_kind": "",
            "cer": None,
            "gold": False,
            "status": "missing",
        }
        if not audio:
            rows.append(row)
            continue
        if transcribe is None:
            row["status"] = "registered"
            rows.append(row)
            continue
        try:
            hyp = transcribe(audio, t.get("dialect", ""))
        except Exception as e:  # noqa: BLE001
            row["status"] = f"asr_error: {e}"
            rows.append(row)
            continue
        row["asr_text"] = hyp
        # 参考文本选择:A/C 用 ref_hint;B 只认人工填写的 dialect_text
        manual = (t.get("dialect_text") or "").strip()
        if track in ("A_TERM", "C_NUM") and row["ref_hint"]:
            row["reference"], row["reference_kind"] = row["ref_hint"], "ref_hint"
        elif manual:
            row["reference"], row["reference_kind"], row["gold"] = manual, "dialect_text", True
        if row["reference"]:
            row["cer"] = cer(row["reference"], hyp)
        row["status"] = "aligned" if hyp else "empty"
        if row["cer"] is not None and row["cer"] > args.min_cer_dump:
            bad.append(row)
        rows.append(row)
        if i % 10 == 0:
            print(f"  ... {i}/{len(tasks)}")

    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    # 汇总:分 track 报 CER,并明确标注样本量与口径
    print("\n=== 对齐结果 ===")
    for track in ("A_TERM", "C_NUM", "B_ASK"):
        sub = [r for r in rows if r["track"] == track and r["cer"] is not None]
        recv = [r for r in rows if r["track"] == track and r["audio_path"]]
        if recv:
            print(f"  {track}: 收到 {len(recv)} 条,可算 CER {len(sub)} 条", end="")
            if sub:
                avg = sum(r["cer"] for r in sub) / len(sub)
                print(f", 平均 CER {avg:.4f} (1-CER {100 * (1 - avg):.2f}%)")
            else:
                hint = "(B 类需先填 dialect_text)" if track == "B_ASK" else "(未产出转写)"
                print(hint)
    gold = [r for r in rows if r["gold"] and r["cer"] is not None]
    if gold:
        avg = sum(r["cer"] for r in gold) / len(gold)
        print(f"  B 类 gold 子集: {len(gold)} 条,平均 CER {avg:.4f}")
    miss = sum(1 for r in rows if r["status"] == "missing")
    print(f"  缺失录音: {miss} 条")
    print(f"[align] 明细 -> {args.out}")
    if bad:
        bpath = os.path.splitext(args.out)[0] + "_badcases.jsonl"
        with open(bpath, "w", encoding="utf-8") as f:
            for r in bad:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"[align] CER>{args.min_cer_dump} 的 {len(bad)} 条 -> {bpath}"
              "(用来补 _AGRICULTURE_HOTWORDS / _ASR_CORRECTIONS,依据实际错法,别凭空堆词)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
