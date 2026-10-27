#!/usr/bin/env bash
# ============================================================
# ModelScope(魔搭) 免费 Notebook 一键训练脚本
# 在 我的Notebook 的 终端(Terminal) 内运行
#
# 前置(已在本机完成):
#   python backend/scripts/package_dataset.py --dataset ip102 --compress
#   python backend/scripts/split_archive.py split --input datasets/images/packages/ip102.tar.gz --size 2000
#   把 ip102.tar.gz.part_* 全部上传到 ModelScope 私有数据集, 或直接 wget/拖拽到 /mnt/workspace/
#
# 文件上传到 /mnt/workspace/ 后运行:
#   bash modelscope_train.sh ip102 30 small 128
#   参数: dataset epochs model batch
#
# 产物: /mnt/workspace/output/model.tar.gz (含 mobilenetv3_plant.pt + labels.json)
# ============================================================
set -e

DATASET="${1:-ip102}"
EPOCHS="${2:-30}"
MODEL="${3:-small}"
BATCH="${4:-128}"

WS=/mnt/workspace
DATA_DIR=$WS/data
PROJ=$WS/proj

echo "============================================"
echo "ModelScope 训练: dataset=$DATASET epochs=$EPOCHS model=$MODEL batch=$BATCH"
echo "============================================"

# 1. 依赖
echo ">> 安装依赖..."
pip install -q torchvision pillow numpy \
    -i https://mirrors.aliyun.com/pypi/simple/ 2>/dev/null || \
pip install -q torchvision pillow numpy

# 2. 合并分片(如果上传的是 .part_* 分片)
echo ">> 准备数据..."
mkdir -p "$DATA_DIR"
if ls $WS/${DATASET}.tar.gz.part_* >/dev/null 2>&1; then
    echo "  检测到分片, 正在合并..."
    python3 - "$WS" "$DATASET" "$DATA_DIR" <<'PY'
import sys
ws, ds, outdir = sys.argv[1], sys.argv[2], sys.argv[3]
import glob, os
parts = sorted(glob.glob(f"{ws}/{ds}.tar.gz.part_*"))
if not parts:
    raise SystemExit("no parts")
out = f"{outdir}/{ds}.tar.gz"
with open(out, "wb") as o:
    for p in parts:
        with open(p, "rb") as f:
            o.write(f.read())
print("  合并完成:", len(parts), "parts ->", out)
PY
    ARCH="$DATA_DIR/${DATASET}.tar.gz"
elif [ -f "$WS/${DATASET}.tar.gz" ]; then
    ARCH="$WS/${DATASET}.tar.gz"
    cp "$ARCH" "$DATA_DIR/"
elif [ -f "$WS/${DATASET}.tar" ]; then
    ARCH="$WS/${DATASET}.tar"
    cp "$ARCH" "$DATA_DIR/"
else
    echo "[ERROR] 未找到 $WS/${DATASET}.tar(.gz 或 .part_*)"
    exit 1
fi

# 3. 解压(在 /mnt/workspace 下持久)
echo ">> 解压 $ARCH ..."
case "$ARCH" in
  *.tar.gz) tar -xzf "$ARCH" -C "$DATA_DIR" ;;
  *.tar)    tar -xf "$ARCH" -C "$DATA_DIR" ;;
esac
echo "  数据就绪: $DATA_DIR"

# 4. 校验 GPU
echo ">> 校验 GPU..."
python3 -c "import torch; print('CUDA:', torch.cuda.is_available()); print('GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE')"

# 5. 组装 PROJECT_ROOT 目录结构 (与 train_mobilenet.py 期望一致)
echo ">> 组装项目结构..."
mkdir -p "$PROJ/backend/scripts"
mkdir -p "$PROJ/datasets/images/manifests"
mkdir -p "$PROJ/datasets/images/scripts"
if [ -f "$WS/train_mobilenet.py" ]; then
  cp "$WS/train_mobilenet.py" "$PROJ/backend/scripts/"
else
  echo "[ERROR] 未找到 /mnt/workspace/train_mobilenet.py"
  exit 1
fi
# IP102 数据: sources/ip102/classification/{train,val,test}
if [ -d "$DATA_DIR/ip102" ]; then
  mkdir -p "$PROJ/datasets/images/sources"
  rm -rf "$PROJ/datasets/images/sources/ip102"
  cp -r "$DATA_DIR/ip102" "$PROJ/datasets/images/sources/ip102"
fi
# pvpd 扁平数据 -> sources_pvpd
if [ -d "$DATA_DIR/pvpd" ]; then
  mkdir -p "$PROJ/datasets/images/sources_pvpd"
  rm -rf "$PROJ/datasets/images/sources_pvpd"
  cp -r "$DATA_DIR/pvpd" "$PROJ/datasets/images/sources_pvpd"
fi
# 类名映射
if [ -f "$WS/ip102_classes_cn.json" ]; then
  cp "$WS/ip102_classes_cn.json" "$PROJ/datasets/images/scripts/"
fi
# manifests
if [ -d "$WS/manifests" ]; then
  cp "$WS/manifests"/*.jsonl "$PROJ/datasets/images/manifests/" 2>/dev/null || true
fi

# pvpd/all: 扁平目录需重建 manifest (image_path -> 本地扁平路径)
if [ "$DATASET" == "pvpd" ] || [ "$DATASET" == "all" ]; then
  echo ">> 重建 pvpd manifest..."
  python3 - "$PROJ" <<'PY'
import json, pathlib, sys
proj = pathlib.Path(sys.argv[1])
pvpd = proj / "datasets/images/sources_pvpd"
# train_mobilenet.py --dataset pvpd 会读 plantvillage_manifest.jsonl
out = proj / "datasets/images/manifests/plantvillage_manifest.jsonl"
# 去掉重复的 plantdoc manifest, 避免重复计数
(proj / "datasets/images/manifests/plantdoc_manifest.jsonl").unlink(missing_ok=True)
(proj / "datasets/images/manifests/all_manifest.jsonl").unlink(missing_ok=True)
out.parent.mkdir(parents=True, exist_ok=True)
with out.open("w", encoding="utf-8") as fo:
    for img in sorted(pvpd.glob("*")):
        if img.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            continue
        parts = img.stem.split("_")
        rec = {"crop": parts[0], "disease": parts[1],
               "image_path": str(img), "verification": 1}
        fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
print("  manifest 已生成:", out)
PY
fi

# 6. 训练
echo ">> 开始训练..."
cd "$PROJ"
python backend/scripts/train_mobilenet.py \
    --dataset "$DATASET" \
    --epochs "$EPOCHS" \
    --model "$MODEL" \
    --batch-size "$BATCH" \
    --num-workers 4

# 7. 打包模型
echo ">> 打包模型..."
OUT=$WS/output
mkdir -p "$OUT"
cp backend/data/image_model/mobilenetv3_plant.pt "$OUT/"
cp backend/data/image_model/labels.json "$OUT/"
cd "$OUT"
tar -czf model.tar.gz mobilenetv3_plant.pt labels.json

echo ""
echo "============================================"
echo "训练完成! 产物: $OUT/model.tar.gz"
echo "下载到本地后解压到 backend/data/image_model/"
echo "  (在 Notebook 里下载, 或在本地 scp)"
echo "============================================"
