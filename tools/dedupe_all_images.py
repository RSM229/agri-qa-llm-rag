"""对合并目录做内容级去重：同 md5 只保留一条硬链接，其余删除链接项。

只删 all/ 里的「链接项」，源目录（sources / classification / yolo）一个字节都不会动——
硬链接的 inode 由源文件持有，删除链接不释放也不影响数据。
被合并掉的文件名不会丢失，全部记录进 manifest，便于追溯来源。

用法：
  python tools/dedupe_all_images.py --scan     # 只算 md5 并出报告（只读）
  python tools/dedupe_all_images.py --apply    # 按扫描结果删除重复链接项
"""
import argparse
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALL_DIR = os.path.join(ROOT, 'datasets', 'images', 'all')
SCAN_FILE = os.path.join(ROOT, '.workbuddy', 'tmp', 'all_md5.jsonl')
MANIFEST = os.path.join(ROOT, 'datasets', 'images', 'dedup_manifest.json')

# 代表优先级：同一份内容优先保留来自「原始数据集」的条目，划分集副本让位。
PREFIX_PRIORITY = ['ipc__', 'cls__', 'pv__', 'pd__', 'ipd__', 'ipnc1__', 'ps__', 'psv2__']


def _prefix(name):
    return name.split('__', 1)[0] + '__' if '__' in name else name


def _rank(name):
    p = _prefix(name)
    return PREFIX_PRIORITY.index(p) if p in PREFIX_PRIORITY else len(PREFIX_PRIORITY)


def md5_of(path, chunk=1 << 20):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for c in iter(lambda: f.read(chunk), b''):
            h.update(c)
    return h.hexdigest()


def scan():
    os.makedirs(os.path.dirname(SCAN_FILE), exist_ok=True)
    names = sorted(e.name for e in os.scandir(ALL_DIR)
                   if e.is_file() and e.name.lower().endswith(
                       ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.tif', '.tiff')))
    print(f'待扫描 : {len(names)}')
    by_prefix = Counter()
    digests = defaultdict(list)
    with open(SCAN_FILE, 'w', encoding='utf-8') as out:
        for i, name in enumerate(names):
            digest = md5_of(os.path.join(ALL_DIR, name))
            digests[digest].append(name)
            by_prefix[_prefix(name)] += 1
            out.write(json.dumps({'name': name, 'md5': digest}, ensure_ascii=False) + '\n')
            if (i + 1) % 20000 == 0:
                print(f'   进度 {i + 1}/{len(names)}', flush=True)
    uniq = len(digests)
    print(f'\n扫描完成 -> {SCAN_FILE}')
    print(f'条目总数   : {len(names)}')
    print(f'唯一内容数 : {uniq}')
    print(f'重复条目   : {len(names) - uniq}')
    print('\n各前缀条数:')
    for p, c in by_prefix.most_common():
        print(f'   {p:10s} {c:7d}')
    dup_groups = {d: v for d, v in digests.items() if len(v) > 1}
    print(f'\n重复组数   : {len(dup_groups)}')
    pair = Counter()
    for v in dup_groups.values():
        pair[tuple(sorted(_prefix(n) for n in v))] += 1
    print('重复前缀组合 (前8):')
    for combo, c in pair.most_common(8):
        print(f'   {" + ".join(combo):45s} {c:6d} 组')
    return digests


def load_digests():
    digests = defaultdict(list)
    with open(SCAN_FILE, encoding='utf-8') as f:
        for line in f:
            rec = json.loads(line)
            digests[rec['md5']].append(rec['name'])
    return digests


def apply(digests):
    keep, drop, manifest = [], [], {}
    for digest, names in digests.items():
        names_sorted = sorted(names, key=lambda n: (_rank(n), n))
        keep.append(names_sorted[0])
        if len(names_sorted) > 1:
            drop.extend(names_sorted[1:])
            manifest[digest] = {'kept': names_sorted[0], 'merged': names_sorted[1:]}
    print(f'保留 : {len(keep)}')
    print(f'删除 : {len(drop)}')
    # manifest 先落盘：即使删除过程被中断，也已完整记录可还原的映射关系。
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print(f'manifest 已写出 : {MANIFEST}')
    removed = skipped = failed = 0
    for name in drop:
        path = os.path.join(ALL_DIR, name)
        if not os.path.exists(path):
            skipped += 1
            continue
        try:
            os.remove(path)
            removed += 1
        except OSError as exc:
            failed += 1
            if failed <= 5:
                print(f'   失败 {name}: {exc}')
        if (removed + skipped + failed) % 20000 == 0 and removed + skipped + failed:
            print(f'   进度 {removed + skipped + failed}/{len(drop)}', flush=True)
    print(f'\n已删除链接项 : {removed}  跳过(已不存在) : {skipped}  失败 : {failed}')
    print(f'目录内剩余   : {sum(1 for _ in os.scandir(ALL_DIR))}')
    return removed, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scan', action='store_true')
    ap.add_argument('--apply', action='store_true')
    args = ap.parse_args()
    if not (args.scan or args.apply):
        ap.error('必须指定 --scan 或 --apply')
    if args.scan:
        scan()
    else:
        apply(load_digests())


if __name__ == '__main__':
    sys.exit(main())
