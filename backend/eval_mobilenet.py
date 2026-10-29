#!/usr/bin/env python3
"""在线上 MobileNetV3 权重(117类)上评测 IP102 测试集。

⚠️ 与 `evaluation/image_eval.py` 别混用：本脚本评测**线上部署权重**
`backend/data/image_model/mobilenetv3_plant.pt`(117类)；而 image_eval.py 每次
**临时训练**一个13类子集模型跑完即弃(不保存权重)，用于论文「13类评测子集」
准确率(13类已核验为117类子集)。两者对象不同，数字不可互相替代。

历史bug(2026-10-29修)：原先硬编码了另一项目的绝对路径
`D:/训练项目/基于大模型与RAG的农产品病虫害智能问问系统/backend/scripts`，
项目更名/迁移后该目录不存在 → 一跑就 ModuleNotFoundError。改为相对本文件推导。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.join(_HERE, "scripts")
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

from train_mobilenet import evaluate  # noqa: E402

if __name__ == "__main__":
    evaluate({"dataset": "ip102", "eval": True})
