#!/usr/bin/env python3
"""大文件拆分/合并脚本: 把超大的数据包(如 3GB 的 ip102.tar.gz)按大小拆成多个分片,
便于上传到 ModelScope 私有数据集(<2GB/个)后再在云端合并。

用法:
  拆分:  python split_archive.py split --input path/to/ip102.tar.gz --size 1024
  合并:  python split_archive.py merge --input path/to/ip102.tar.gz.part_0 --output restored.tar.gz
  校验:  python split_archive.py check --input path/to/ip102.tar.gz.part_0

说明:
  - size 单位为 MB, 默认 1024(=1GB), 云端 ModelScope 建议 <2GB 即 size<=2000
  - 拆分会生成 <前缀>.part_0, <前缀>.part_1, ... , 并附一个 .part_manifest 记录分片信息
  - 合并按 manifest 顺序重组, 还原原始文件
"""
import argparse
import hashlib
import os
import sys
from pathlib import Path

CHUNK = 1024 * 1024  # 1MB 读写块


def split_file(input_path, size_mb):
    src = Path(input_path)
    if not src.exists():
        print(f"[X] 文件不存在: {src}")
        return False

    total = src.stat().st_size
    part_bytes = size_mb * 1024 * 1024
    print(f"拆分: {src.name} ({total/1024**3:.2f} GB) -> 每个分片 {size_mb}MB")

    src_fp = src.open("rb")
    part_idx = 0
    while True:
        part_path = src.parent / f"{src.name}.part_{part_idx}"
        with part_path.open("wb") as out:
            written = 0
            while written < part_bytes:
                chunk = src_fp.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                written += len(chunk)
        size_gb = part_path.stat().st_size / 1024**3
        print(f"  {part_path.name}: {size_gb:.2f} GB")
        part_idx += 1
        if part_bytes > total and written < part_bytes:
            break
        # 判断是否读完
        remaining = total - src_fp.tell()
        if remaining <= 0:
            break
        if part_path.stat().st_size < part_bytes:
            break
    src_fp.close()

    # 写 manifest
    parts = [f"{src.name}.part_{i}" for i in range(part_idx)]
    manifest = src.parent / f"{src.name}.part_manifest"
    lines = [str(total), src.name] + parts
    manifest.write_text("\n".join(lines), encoding="utf-8")
    print(f"完成! 共 {part_idx} 个分片, manifest: {manifest.name}")
    print("上传时请把所有这些 .part_* 文件都上传到 ModelScope 数据集")
    return True


def merge_file(input_part, output):
    part_path = Path(input_part)
    manifest = part_path.parent / f"{part_path.name.rsplit('.part_', 1)[0]}.part_manifest"
    if not manifest.exists():
        print(f"[X] manifest 不存在: {manifest}")
        return False

    lines = manifest.read_text(encoding="utf-8").strip().split("\n")
    if not lines:
        print("[X] manifest 为空")
        return False
    total_size = int(lines[0])
    parts = lines[2:]
    print(f"合并 {len(parts)} 个分片 -> {output} (共 {total_size/1024**3:.2f} GB)")

    out_path = Path(output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as out:
        for p in parts:
            fp = manifest.parent / p
            if not fp.exists():
                print(f"[X] 缺少分片: {fp}")
                return False
            with fp.open("rb") as f:
                while True:
                    chunk = f.read(CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
    actual = out_path.stat().st_size
    if actual != total_size:
        print(f"[WARN] 大小不一致: 期望 {total_size}, 实际 {actual}")
    else:
        print(f"完成! 还原文件: {out_path} ({actual/1024**3:.2f} GB)")
    return True


def check_parts(input_part):
    part_path = Path(input_part)
    manifest = part_path.parent / f"{part_path.name.rsplit('.part_', 1)[0]}.part_manifest"
    if not manifest.exists():
        print(f"[X] manifest 不存在: {manifest}")
        return False
    lines = manifest.read_text(encoding="utf-8").strip().split("\n")
    total_size = int(lines[0])
    parts = lines[2:]
    missing = [p for p in parts if not (manifest.parent / p).exists()]
    if missing:
        print(f"[X] 缺失分片: {missing}")
        return False
    for p in parts:
        print(f"  OK {p}: {(manifest.parent / p).stat().st_size/1024**3:.2f} GB")
    print(f"全部 {len(parts)} 个分片就绪, 可合并还原 {total_size/1024**3:.2f} GB")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="大文件拆分/合并")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_split = sub.add_parser("split", help="拆分大文件")
    p_split.add_argument("--input", required=True, help="输入文件路径")
    p_split.add_argument("--size", type=int, default=1024, help="每个分片大小(MB), 默认1024")

    p_merge = sub.add_parser("merge", help="合并分片")
    p_merge.add_argument("--input", required=True, help="任一分片路径, 如 x.tar.gz.part_0")
    p_merge.add_argument("--output", required=True, help="还原后的输出路径")

    p_check = sub.add_parser("check", help="检查分片完整性")
    p_check.add_argument("--input", required=True, help="任一分片路径")

    args = parser.parse_args()
    if args.cmd == "split":
        split_file(args.input, args.size)
    elif args.cmd == "merge":
        merge_file(args.input, args.output)
    elif args.cmd == "check":
        check_parts(args.input)
