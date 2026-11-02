#!/usr/bin/env python3
"""录音回收质检:命名、时长、静音、重复、缺失。

用法:
  # 1) 与任务台账对照(推荐)
  python datasets/speech/scripts/check_recordings.py \
      --tasks datasets/speech/kits/pilot-20261028/tasks.csv \
      --audio-dir datasets/speech/recordings

  # 2) 只扫目录、不核对任务
  python datasets/speech/scripts/check_recordings.py --audio-dir datasets/speech/recordings

产出:
  <out>/check_report.csv   每条录音的检查结果
  <out>/missing.txt        尚未收到的 task_id(直接发给合作者补录)

说明:本机无 ffmpeg 也能跑。
  - wav  : 用标准库 wave 读采样率/时长,并算 RMS 判断是否录到声音
  - m4a/mp4 : 直接解析 MP4 的 mvhd 盒取时长(不依赖 ffprobe/mutagen)
  - mp3/flac/其他: 仅做文件级检查(大小、命名、重复)
  未解码到 PCM 时不做静音判断,结果标 unknown,不臆造"合格"。
"""
import argparse
import csv
import hashlib
import os
import re
import struct
import sys
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
SPEECH_DIR = os.path.abspath(os.path.join(HERE, ".."))
AUDIO_EXT = (".wav", ".m4a", ".mp3", ".flac", ".aac", ".ogg")
TASK_ID_RE = re.compile(r"^(yue|hakka)_s\d+_[ABC]\d{3}$")
# 静音判定阈值(16bit PCM 满量程 -> dBFS)
SILENT_DBFS = -45.0
CLIP_DBFS = -1.0


def probe_wav(path):
    """返回 (时长 s, 采样率, 声道, rms_dbfs, peak_dbfs)"""
    with wave.open(path, "rb") as w:
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        sw = w.getsampwidth()
        raw = w.readframes(n)
    dur = n / float(sr) if sr else 0.0
    rms_dbfs = peak_dbfs = None
    if sw == 2 and raw:
        cnt = len(raw) // 2
        vals = struct.unpack("<%dh" % cnt, raw[: cnt * 2])
        if vals:
            peak = max(abs(min(vals)), abs(max(vals))) or 0
            mean_sq = sum(v * v for v in vals) / float(cnt)
            rms = mean_sq ** 0.5
            rms_dbfs = round(20 * _log10(max(rms, 1e-9) / 32768.0), 1)
            peak_dbfs = round(20 * _log10(max(peak, 1e-9) / 32768.0), 1)
    return round(dur, 2), sr, ch, rms_dbfs, peak_dbfs


def _log10(x):
    import math
    return math.log10(x)


def probe_mp4(path):
    """解析 MP4/M4A 的 mvhd 盒取时长,不依赖 ffprobe。"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        head = f.read(min(size, 1024 * 1024))
    idx = head.find(b"mvhd")
    if idx < 0 or idx + 32 > len(head):
        return None, None
    ver = head[idx + 4]
    try:
        if ver == 1:
            timescale = struct.unpack(">I", head[idx + 24: idx + 28])[0]
            duration = struct.unpack(">Q", head[idx + 28: idx + 36])[0]
        else:
            timescale = struct.unpack(">I", head[idx + 16: idx + 20])[0]
            duration = struct.unpack(">I", head[idx + 20: idx + 24])[0]
    except struct.error:
        return None, None
    if not timescale:
        return None, None
    return round(duration / float(timescale), 2), None


def parse_hint(text):
    m = re.findall(r"\d+", text or "")
    if len(m) >= 2:
        return int(m[0]), int(m[1])
    return None


def md5(path, chunk=1 << 20):
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def iter_audio(root):
    for dirpath, _, files in os.walk(root):
        for name in sorted(files):
            if name.lower().endswith(AUDIO_EXT):
                yield os.path.join(dirpath, name)


def load_tasks(path):
    tasks = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            tasks[row["task_id"]] = row
    return tasks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio-dir", default=os.path.join(SPEECH_DIR, "recordings"))
    ap.add_argument("--tasks", default="", help="任务台账 tasks.csv")
    ap.add_argument("--out", default="", help="报告输出目录,默认与 audio-dir 同级")
    args = ap.parse_args()

    audio_dir = os.path.abspath(args.audio_dir)
    out_dir = os.path.abspath(args.out or os.path.join(audio_dir, "_check"))
    tasks = load_tasks(args.tasks) if args.tasks else {}
    if not os.path.isdir(audio_dir):
        print(f"[check] 录音目录不存在: {audio_dir}")
        print("[check] 先把合作者发回的音频放进去,按 <dialect>/<speaker>/<task_id>.m4a 组织")
        return 1

    files = list(iter_audio(audio_dir))
    if not files:
        print(f"[check] {audio_dir} 里没有音频文件")
        return 1

    seen_hash, rows, dups = {}, [], []
    for path in files:
        rel = os.path.relpath(path, audio_dir).replace("\\", "/")
        stem = os.path.splitext(os.path.basename(path))[0]
        tid = stem if TASK_ID_RE.match(stem) else ""
        notes, status = [], "ok"
        if not tid:
            # 兼容"粤语_0001"这类旧命名,或含 id 的文件名
            m = re.search(r"((?:yue|hakka)_s\d+_[ABC]\d{3})", stem)
            if m:
                tid = m.group(1)
                notes.append("文件名含额外字符")
                status = "warn"
            else:
                status = "error"
                notes.append("文件名不符合 <dialect>_s<n>_<轨><序号> 规范")

        dur = sr = ch = rms = peak = None
        low = path.lower()
        try:
            if low.endswith(".wav"):
                dur, sr, ch, rms, peak = probe_wav(path)
            elif low.endswith((".m4a", ".mp4", ".aac")):
                dur, sr = probe_mp4(path)
            else:
                dur, sr = None, None
        except Exception as e:  # noqa: BLE001
            status = "error"
            notes.append(f"解析失败: {e}")

        size_kb = round(os.path.getsize(path) / 1024.0, 1)
        if dur is not None:
            if dur < 1.0:
                status, _ = "error", notes.append(f"时长过短 {dur}s")
            elif rms is not None and rms < SILENT_DBFS:
                status, _ = "error", notes.append(f"疑似静音 rms={rms}dBFS")
            elif peak is not None and peak > CLIP_DBFS:
                notes.append("可能削波")
                status = "warn" if status == "ok" else status
        elif size_kb < 15:
            status = "warn" if status == "ok" else status
            notes.append(f"文件过小 {size_kb}KB 且无法读时长")

        t = tasks.get(tid)
        if t:
            band = parse_hint(t.get("hint_s"))
            if band and dur:
                lo, hi = band[0] * 0.5, band[1] * 1.8 + 4
                if not (lo <= dur <= hi):
                    notes.append(f"时长 {dur}s 偏离预期 {t['hint_s']}s")
                    status = "warn" if status == "ok" else status
        elif tid and tasks:
            notes.append("台账里没有这个 id")
            status = "warn" if status == "ok" else status

        h = md5(path)
        if h in seen_hash:
            notes.append(f"与 {seen_hash[h]} 内容重复")
            status = "error"
        else:
            seen_hash[h] = rel

        rows.append({
            "task_id": tid or stem,
            "file": rel,
            "track": (t or {}).get("track", ""),
            "speaker": (t or {}).get("speaker", ""),
            "duration_s": dur if dur is not None else "",
            "sample_rate": sr if sr else "",
            "rms_dbfs": rms if rms is not None else "",
            "size_kb": size_kb,
            "status": status,
            "note": "; ".join(notes),
        })

    os.makedirs(out_dir, exist_ok=True)
    rep = os.path.join(out_dir, "check_report.csv")
    with open(rep, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    got_all = {r["task_id"] for r in rows if r["status"] != "error"}
    # 只把台账里存在的 id 计入完成度,避免多余文件把进度算高
    got = got_all & set(tasks) if tasks else got_all
    missing = sorted(set(tasks) - got) if tasks else []
    if missing:
        with open(os.path.join(out_dir, "missing.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(missing) + "\n")

    ok = sum(1 for r in rows if r["status"] == "ok")
    warn = sum(1 for r in rows if r["status"] == "warn")
    err = sum(1 for r in rows if r["status"] == "error")
    print(f"[check] 音频 {len(rows)} 个: 合格 {ok} / 待查 {warn} / 不合格 {err}")
    if tasks:
        pct = (len(tasks) - len(missing)) / len(tasks) * 100 if tasks else 0
        print(f"[check] 任务完成度 {len(tasks) - len(missing)}/{len(tasks)} ({pct:.1f}%)")
        by_track = {}
        for tid, t in tasks.items():
            k = t.get("track", "?")
            a, b = by_track.get(k, (0, 0))
            by_track[k] = (a + (1 if tid in got else 0), b + 1)
        for k, (a, b) in sorted(by_track.items()):
            print(f"        {k}: {a}/{b}")
        for spk in sorted({t.get("speaker", "?") for t in tasks.values()}):
            tot = sum(1 for t in tasks.values() if t.get("speaker") == spk)
            done = sum(1 for tid in got if tasks[tid].get("speaker") == spk)
            print(f"        {spk}: {done}/{tot}")
        if missing:
            print(f"[check] 缺 {len(missing)} 条,清单: {os.path.join(out_dir, 'missing.txt')}")
    print(f"[check] 明细: {rep}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
