#!/usr/bin/env bash
# ============================================================
# ModelScope(魔搭) 免费 Notebook 一键 LLM LoRA 微调脚本 (ms-swift)
# 在 我的Notebook 的 终端(Terminal) 内运行
#
# 数据前置(本机已做):
#   python backend/scripts/convert_to_swift.py
#   将 datasets/text/qa/swift_finetune/{train,val,test}.jsonl 上传到
#   /mnt/workspace/data/  (拖拽上传, 或上传到私有数据集后 wget)
#
# 用法:
#   bash modelscope_llm_train.sh                          # 默认 3B, 3 epochs
#   bash modelscope_llm_train.sh Qwen/Qwen2.5-7B-Instruct 3 16 32
#   参数: model epochs lora_rank lora_alpha
#
# 产物:
#   /mnt/workspace/output/llm/                    # LoRA 检查点
#   /mnt/workspace/output/qwen-agri-merged/       # LoRA 合并后的完整模型
# ============================================================
set -e

MODEL="${1:-Qwen/Qwen2.5-3B-Instruct}"
EPOCHS="${2:-3}"
LORA_RANK="${3:-16}"
LORA_ALPHA="${4:-32}"
BS="${5:-4}"
MAX_LENGTH="${6:-2048}"
LEARNING_RATE=2e-4

WS=/mnt/workspace
DATA=$WS/data
OUT=$WS/output/llm
MERGED_OUT=$WS/output/qwen-agri-merged

echo "============================================"
echo "ModelScope LLM 微调: model=$MODEL epochs=$EPOCHS lora=$LORA_RANK/$LORA_ALPHA"
echo "============================================"

# 1. 依赖
echo ">> 安装依赖..."
pip install -q -U ms-swift modelscope -i https://mirrors.aliyun.com/pypi/simple/ 2>/dev/null || \
pip install -q -U ms-swift modelscope

# 2. 数据检查
echo ">> 检查数据..."
for n in train val test; do
    if [ ! -f "$DATA/$n.jsonl" ]; then
        echo "[ERROR] 缺少 $DATA/$n.jsonl"
        exit 1
    fi
done
echo "  train 行数: $(wc -l < "$DATA/train.jsonl")"
echo "  val 行数:   $(wc -l < "$DATA/val.jsonl")"
echo "  test 行数:  $(wc -l < "$DATA/test.jsonl")"

# 3. 校验 GPU
echo ">> 校验 GPU..."
python3 -c "import torch; print('CUDA:', torch.cuda.is_available()); print('GPU:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE')"

# 4. 训练
echo ">> 开始 LoRA 微调..."
mkdir -p "$OUT"
swift sft \
    --model "$MODEL" \
    --train_type lora \
    --dataset "$DATA/train.jsonl" \
    --val_dataset "$DATA/val.jsonl" \
    --num_train_epochs "$EPOCHS" \
    --lora_rank "$LORA_RANK" \
    --lora_alpha "$LORA_ALPHA" \
    --learning_rate "$LEARNING_RATE" \
    --max_length "$MAX_LENGTH" \
    --batch_size "$BS" \
    --gradient_accumulation_steps 8 \
    --eval_steps 300 \
    --save_steps 500 \
    --logging_steps 20 \
    --output_dir "$OUT"

# 5. 合并 LoRA -> 完整模型
echo ">> 合并 LoRA..."
LAST_CKPT=$(ls -d "$OUT"/checkpoint-* 2>/dev/null | sort -V | tail -1)
if [ -n "$LAST_CKPT" ] && [ -d "$LAST_CKPT" ]; then
    mkdir -p "$MERGED_OUT"
    swift export \
        --model "$MODEL" \
        --adapters "$LAST_CKPT" \
        --merge_lora true \
        --output_dir "$MERGED_OUT"
    echo "  合并完成: $MERGED_OUT"
else
    echo "[warn] 未找到 checkpoint,请查看训练日志确认是否成功"
fi

# 6. 打包
echo ">> 打包..."
cd "$WS"
tar -czf output/agri-llm-lora.tar.gz -C output/llm . 2>/dev/null || true

echo ""
echo "============================================"
echo "训练完成!"
echo "  LoRA 检查点:   $OUT"
echo "  合并完整模型:  $MERGED_OUT"
echo ""
echo "后续部署(二选一):"
echo "  A. 魔搭方舟发布 LoRA -> OpenAI 兼容 endpoint"
echo "  B. vLLM 加载 $MERGED_OUT 启动本地服务"
echo "测评论证: python -m evaluation.qa_generation_eval"
echo "============================================"