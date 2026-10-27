#!/usr/bin/env python3
"""Evaluate MobileNetV3 model on IP102 test set"""
import sys
sys.path.insert(0, 'D:/训练项目/基于大模型与RAG的农产品病虫害智能问问系统/backend/scripts')
from train_mobilenet import evaluate
evaluate({'dataset': 'ip102', 'eval': True})