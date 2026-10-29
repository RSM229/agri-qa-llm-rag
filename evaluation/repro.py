"""评测可复现性工具：固定随机源与线程数，让同一配置能跑出同一数字。

为什么需要本模块
----------------
2026-10-29 实测：`image_eval.py` 在**完全相同**的配置（epochs=3、seed=42、
同一数据集、同一划分）下三次跑出 **74.65% / 77.99% / 83.37%**，跨度 8.72pp，
且**跨越 80% 的 PASS/FAIL 边界** —— 即"图像指标达标"这一结论会随跑动翻转。

根因不是算法不稳定，而是**未固定浮点归约顺序**：
1. `torch.manual_seed(42)` 只固定了权重初始化与 DataLoader 的洗牌序列；
2. CPU 上线程数不同 → 卷积/矩阵乘的分块归约顺序不同 → 结果按位不同；
3. 评测时宿主常有 YOLO 训练并发（5+ 核被占），线程调度进一步漂移；
4. 报告不记录线程数与 torch 版本，事后无法判断两次跑动是否同条件。

本模块把这三件事一次性钉死，并把**环境指纹**写进报告，使产物自证可比性。

⚠️ 代价：`num_threads=1` 会让 CPU 训练显著变慢（实测 4 线程 ~78s/epoch →
单线程约 3~4 倍）。这是换取可复现的必要成本；探索性跑动可不加确定性。

用法
----
    from evaluation.repro import setup_determinism, environment_fingerprint

    env = setup_determinism(seed=42, num_threads=1)   # 在建模/取样之前调用
    ...
    report.update(environment_fingerprint(extra={"epochs": 3}))

`image_eval.py` / `asr_eval.py` 等脚本接入只需两行；在其本体有未提交改动的
过渡期，可用 `evaluation/image_eval_repro.py` 直接获得可复现的图像指标。
"""
from __future__ import annotations

import os
import platform
import random
from typing import Any, Dict, Optional

__all__ = ["setup_determinism", "environment_fingerprint", "REPRO_DOC"]

REPRO_DOC = (
    "确定性设置：固定 random/numpy/torch 种子 + torch.set_num_threads(N) + "
    "use_deterministic_algorithms(True, warn_only)。同配置重复跑应得到相同指标；"
    "若仍不同，说明存在本模块未覆盖的随机源（如 DataLoader worker、文件遍历顺序）。"
)


def setup_determinism(seed: int = 42, num_threads: int = 1,
                      warn_only: bool = True) -> Dict[str, Any]:
    """固定所有已知随机源与线程数，返回实际生效的环境信息。

    Args:
        seed: 随机种子，同时用于 random / numpy / torch。
        num_threads: torch CPU 线程数。**设为 1 才能保证按位可复现**；
            >1 时不同机器的归约分块仍可能不同（本机内重复跑通常一致）。
        warn_only: True 时若某算子无确定性实现只告警不抛错（CPU 评测推荐）；
            False 则直接抛异常，适合需要严格保证的场景。

    Returns:
        dict，含实际生效的 seed / threads / deterministic 开关状态，
        可直接并入报告（见 :func:`environment_fingerprint`）。
    """
    random.seed(seed)
    os.environ.setdefault("PYTHONHASHSEED", str(seed))

    np_threads_set = False
    try:
        import numpy as np
        np.random.seed(seed)
        # numpy 自身的 BLAS 线程也会影响归约顺序
        for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
            os.environ[var] = str(num_threads)
        np_threads_set = True
    except ImportError:
        pass

    torch_info: Dict[str, Any] = {}
    try:
        import torch
        torch.manual_seed(seed)
        torch.set_num_threads(num_threads)
        # CUDA 的确定性需要额外环境变量；CPU 场景下设置无害
        os.environ.setdefault("CUBLAH_WORKSPACE_CONFIG", ":4096:8")
        try:
            torch.use_deterministic_algorithms(True, warn_only=warn_only)
            deterministic = True
        except (RuntimeError, AttributeError) as exc:
            # 老版本 torch 无 warn_only 参数，或某算子不支持
            deterministic = False
            torch_info["deterministic_error"] = f"{type(exc).__name__}: {exc}"
        torch_info = {
            "torch_version": torch.__version__,
            "torch_threads": torch.get_num_threads(),
            "deterministic_algorithms": deterministic,
            "cuda_available": torch.cuda.is_available(),
            **torch_info,
        }
    except ImportError:
        torch_info = {"torch_version": None}

    return {
        "seed": seed,
        "num_threads": num_threads,
        "numpy_seeded": np_threads_set,
        **torch_info,
    }


def environment_fingerprint(extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """采集环境指纹，写入报告以证明两次跑动是否同条件。

    报告里只有准确率数字时，无法判断"复现不出"是配置差异还是环境差异；
    有了指纹就能直接对比（例如线程数 4 vs 1、torch 2.14 vs 2.15）。
    """
    fp: Dict[str, Any] = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "omp_num_threads": os.environ.get("OMP_NUM_THREADS"),
        "git_head": _git_head(),
    }
    try:
        import torch
        fp["torch_version"] = torch.__version__
        fp["torch_threads"] = torch.get_num_threads()
    except ImportError:
        fp["torch_version"] = None
    if extra:
        fp.update(extra)
    return fp


def _git_head() -> Optional[str]:
    """当前 HEAD（短 SHA）；非 git 环境或不可用时返回 None。"""
    import subprocess
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            capture_output=True, text=True, timeout=10,
        )
        return out.stdout.strip() or None
    except Exception:
        return None
