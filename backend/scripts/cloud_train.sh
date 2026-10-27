#!/usr/bin/env bash
# ============================================================
# GPU 云实例一键训练 + 打包下载脚本 (在 SSH/Jupyter 终端内运行)
# 适用于 AutoDL / 恒源云 / sumw 等通用 GPU 云平台
#
# 上传准备(本机执行):
#   1. 打数据包:   python backend/scripts/package_dataset.py --dataset ip102 --compress
#   2. 上传到实例(以 /root 为例):
#        scp datasets/images/packages/ip102.tar.gz root@<host>:/root/
#   3. 上传训练脚本与类名映射:
#        scp backend/scripts/train_mobilenet.py root@<host>:/root/
#        scp -r datasets/images/scripts/ip102_classes_cn.json root@<host>:/root/
#        (pqpd/all 需额外上传 manifests: scp -r datasets/images/manifests root@<host>:/root/)
#
# 用法(在实例上):
#   bash cloud_train.sh                      # 默认 ip102, 5 轮, small
#   bash cloud_train.sh ip102 10 small 64    # ds epochs model batch
#   bash cloud_train.sh pvpd 20 small 64
#
# 产物:
#   /root/output/model.tar.gz  (含 mobilenetv3_plant.pt + labels.json)
#   下载回本机: scp root@<host>:/root/output/model.tar.gz ./
# ============================================================
set -e

DATASET="${1:-ip102}"
EPOCHS="${2:-5}"
MODEL="${3:-small}"
BATCH="${4:-64}"

echo "============================================"
echo "配置: dataset=$DATASET epochs=$EPOCHS model=$MODEL batch=$BATCH"
echo "============================================"

# 1. 安装依赖
echo ">> 安装依赖..."
pip install -q --upgrade pip
pip install -q torch torchvision pillow numpy

# 2. 解压数据
echo ">> 解压数据包..."
DATA_DIR=/root/data
mkdir -p "$DATA_DIR"
if [ -f /root/${DATASET}.tar.gz ]; then
    tar -xzf /root/${DATASET}.tar.gz -C "$DATA_DIR"
elif [ -f /root/${DATASET}.tar ]; then
    tar -xf /root/${DATASET}.tar -C "$DATA_DIR"
else
    echo "[ERROR] 未找到 /root/${DATASET}.tar(.gz), 请先上传数据包"
    exit 1
fi

# 3. 校验 GPU
echo ">> 校验 GPU..."
python -c "import torch; print('CUDA:', torch.cuda.is_available()); print('GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE')"

# 4. 将训练脚本与数据拼接到项目期望的目录结构
#    train_mobilenet.py 期望 PROJECT_ROOT/datasets/images/sources/ip102/classification
PROJ=/root/proj
mkdir -p "$PROJ/backend/scripts"
mkdir -p "$PROJ/datasets/images/manifests"
# 训练脚本(上传到 /root/train_mobilenet.py)
if [ -f /root/train_mobilenet.py ]; then
  cp /root/train_mobilenet.py "$PROJ/backend/scripts/train_mobilenet.py"
else
  echo "[ERROR] 未找到 /root/train_mobilenet.py, 请先上传训练脚本"
  exit 1
fi
# 数据
if ls "$DATA_DIR/ip102" >/dev/null 2>&1; then
    mkdir -p "$PROJ/datasets/images/sources"
    ln -sfn "$DATA_DIR/ip102" "$PROJ/datasets/images/sources/ip102"
fi
if ls "$DATA_DIR/pvpd" >/dev/null 2>&1; then
    mkdir -p "$PROJ/datasets/images/sources_pvpd"
    ln -sfn "$DATA_DIR/pvpd" "$PROJ/datasets/images/sources_pvpd"
fi
# 类名映射 & manifests
mkdir -p "$PROJ/datasets/images/scripts"
if [ -f /root/ip102_classes_cn.json ]; then
  cp /root/ip102_classes_cn.json "$PROJ/datasets/images/scripts/ip102_classes_cn.json"
fi
if [ -d /root/manifests ]; then
  cp /root/manifests/*.jsonl "$PROJ/datasets/images/manifests/" 2>/dev/null || true
fi

# pvpd 数据由 manifest 解析 -> 打包时是扁平目录, 需把 image_path 替换成本地路径
# 由于扁平打包丢了原路径, 这里为 pvpd/all 场景重建 manifest(按 sources_pvpd 目录)
if [ "$DATASET" == "pvpd" ] || [ "$DATASET" == "all" ]; then
    echo ">> 重建 pvpd manifest (指向扁平目录)..."
    python3 - <<'PY'
import json, pathlib, os
src = pathlib.Path("/root/proj/datasets/images/sources")
pvpd = pathlib.Path("/root/proj/datasets/images/sources_pvpd")
if pvpd.exists():
    # 重建一个合并 manifest: 从文件名反推 label
    out = pathlib.Path("/root/proj/datasets/images/manifests/all_manifest.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fo:
        for img in sorted(pvpd.glob("*")):
            if img.suffix.lower() not in (".jpg", ".jpeg", ".png"):
                continue
            stem = img.stem  # crop_disease_idx
            parts = stem.split("_")
            crop, disease = parts[0], parts[1]
            # 有可能 crop/disease 本身含下划线, 取前两段
            rec = {
                "crop": crop, "disease": disease,
                "image_path": str(img).replace("\\", "/"),
                "verification": 1,
            }
            fo.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"  重建 manifest: {out}")
PY
fi

# 5. 训练
echo ">> 开始训练..."
OUT=/root/output
mkdir -p "$OUT"
cd "$PROJ"
python backend/scripts/train_mobilenet.py \
    --dataset "$DATASET" \
    --epochs "$EPOCHS" \
    --model "$MODEL" \
    --batch-size "$BATCH" \
    --num-workers 4

# 6. 打包模型+标签
echo ">> 打包模型..."
cp backend/data/image_model/mobilenetv3_plant.pt "$OUT/"
cp backend/data/image_model/labels.json "$OUT/"
cp backend/scripts/train_mobilenet.py "$OUT/" 2>/dev/null || true
cd "$OUT"
tar -czf model.tar.gz mobilenetv3_plant.pt labels.json

echo ""
echo "============================================"
echo "训练完成! 产物在 /root/output/model.tar.gz"
echo "在本机执行下载:"
echo "  scp root@<host>:/root/output/model.tar.gz ./"
echo "解压并部署到 backend/data/image_model/"
echo "============================================"
