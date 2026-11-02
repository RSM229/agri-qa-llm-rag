"""把散落在各处的图片用硬链接汇总到一个平铺目录。

为什么不移动：classification/train|val|test 与 datasets/images/sources 被
train_mobilenet.py、image_eval 等脚本按原路径读取，移动会直接弄坏这些链路。
硬链接在 NTFS 上不额外占数据块，读取行为与原文件完全一致。

命名规则：统一加来源前缀，保证全局唯一且可追溯来源：
  pv__   sources/plantvillage/<类别>/          (UUID 开头，天然唯一)
  pd__   sources/plantdoc/<split>/<类别>/      (原名可能重复，带上类别)
  ipc__  sources/ip102/classification/<split>/<类别ID>/
  ipd__  yolo/ip102_det/JPEGImages/            (IP+数字)
  ipnc1__ yolo/ip102_det/yolo_nc1/             (IP+数字，与上者同命名空间)
  ps__   yolo/pseudo/                          (pseudo_XXXXX_0)
  psv2__ yolo/pseudo_v2/                       (与 pseudo 同名，须区分)
  cls__  classification/<split>/<类别ID>/      (纯数字名，必冲突，故带 split 与类别)

用法：
  python tools/merge_all_images.py --dry      # 只出清单与冲突报告
  python tools/merge_all_images.py --link     # 真建硬链接
"""
import argparse
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.tif', '.tiff')
DEFAULT_OUT = os.path.join(ROOT, 'datasets', 'images', 'all')


def _walk_images(base):
    """产出 (绝对路径, 该文件相对于 base 的目录部分)。"""
    for dirpath, _dirnames, filenames in os.walk(base):
        rel_dir = os.path.relpath(dirpath, base)
        for name in filenames:
            if name.lower().endswith(IMG_EXT):
                yield os.path.join(dirpath, name), '' if rel_dir == '.' else rel_dir


def collect():
    """返回 [(源绝对路径, 目标文件名, 来源标签)]。"""
    items = []

    src = os.path.join(ROOT, 'datasets', 'images', 'sources')
    for path, rel in _walk_images(os.path.join(src, 'plantvillage')):
        items.append((path, 'pv__' + os.path.basename(path), 'plantvillage'))
    for path, rel in _walk_images(os.path.join(src, 'plantdoc')):
        # rel = <split>/<类别>
        items.append((path, 'pd__' + rel.replace(os.sep, '_') + '__' + os.path.basename(path), 'plantdoc'))
    for path, rel in _walk_images(os.path.join(src, 'ip102', 'classification')):
        # rel = <split>/<类别ID>
        items.append((path, 'ipc__' + rel.replace(os.sep, '_') + '__' + os.path.basename(path), 'ip102/classification'))

    yolo = os.path.join(ROOT, 'datasets', 'images', 'yolo')
    for path, _rel in _walk_images(os.path.join(yolo, 'ip102_det', 'JPEGImages')):
        items.append((path, 'ipd__' + os.path.basename(path), 'yolo/ip102_det/JPEGImages'))
    for path, _rel in _walk_images(os.path.join(yolo, 'ip102_det', 'yolo_nc1')):
        items.append((path, 'ipnc1__' + os.path.basename(path), 'yolo/ip102_det/yolo_nc1'))
    for path, _rel in _walk_images(os.path.join(yolo, 'pseudo')):
        items.append((path, 'ps__' + os.path.basename(path), 'yolo/pseudo'))
    for path, _rel in _walk_images(os.path.join(yolo, 'pseudo_v2')):
        items.append((path, 'psv2__' + os.path.basename(path), 'yolo/pseudo_v2'))

    cls = os.path.join(ROOT, 'classification')
    for path, rel in _walk_images(cls):
        # rel = <split>/<类别ID>
        items.append((path, 'cls__' + rel.replace(os.sep, '_') + '__' + os.path.basename(path), 'classification'))

    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--dry', action='store_true', help='只统计，不写盘')
    ap.add_argument('--link', action='store_true', help='创建硬链接')
    args = ap.parse_args()
    if not (args.dry or args.link):
        ap.error('必须指定 --dry 或 --link')

    items = collect()
    names = Counter(name for _p, name, _t in items)
    dup = {n: c for n, c in names.items() if c > 1}
    by_source = Counter(tag for _p, _n, tag in items)

    print(f'源图片总数 : {len(items)}')
    print(f'目标目录   : {args.out}')
    print('来源分布   :')
    for tag, c in by_source.most_common():
        print(f'   {tag:24s} {c:7d}')
    print(f'重名冲突   : {len(dup)} 组')
    for n, c in list(dup.items())[:10]:
        print(f'   ! {n}  x{c}')

    if args.dry:
        print('\n[dry-run] 未写入任何文件')
        return 0

    os.makedirs(args.out, exist_ok=True)
    created = skipped = failed = 0
    for path, name, _tag in items:
        dst = os.path.join(args.out, name)
        if os.path.exists(dst):
            skipped += 1
            continue
        try:
            os.link(path, dst)
            created += 1
        except OSError as exc:
            failed += 1
            if failed <= 5:
                print(f'   失败 {name}: {exc}')
        if (created + skipped + failed) % 20000 == 0:
            print(f'   进度 {created + skipped + failed}/{len(items)}', flush=True)

    print(f'\n新建硬链接 : {created}')
    print(f'已存在跳过 : {skipped}')
    print(f'失败       : {failed}')
    print(f'目录内实际 : {len(os.listdir(args.out))}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
