"""测试隔离：禁止测试进程写入线上向量索引。

背景（2026-10-30）：有一次 pytest 在进程内触发了全量重建
（`build_index(force_rebuild=True)` → `publish_snapshot`），把线上
`RAG_PERSIST_DIR` 的 current.json 指针从 7927 块（`knowledge-20261023-014038-9cadce6e`）
切到了 12549 块，线上问答随即改用了一套未经评测的索引。

治本做法不是逐条锁定「哪个测试不老实」，而是在边界上隔离：
在导入 `app` 之前，把 `RAG_PERSIST_DIR` 指向线上目录的**临时副本**，
测试的读与写都落在副本上；线上目录对测试进程只读。

隔离开关：`RAG_TEST_NO_ISOLATION=1` 可临时关闭（例如需要针对真实索引做只读核对）。
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]

# 仓库根与 backend 是两个不同的包根：`app` 在 backend 下，评测用的 `evaluation`
# 在仓库根下。pytest 只会把 backend 放进 sys.path，于是
# `from evaluation import run_all` 在收集阶段就 ImportError。
# conftest 顶层代码先于测试模块导入执行，在此补上仓库根即可。
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))


def _live_persist_dir() -> Path | None:
    """线上向量目录：优先环境变量（容器内由 compose 注入），否则按源码树推导。"""
    configured = os.environ.get("RAG_PERSIST_DIR")
    if configured:
        path = Path(configured)
        return path if path.is_absolute() else (_REPO_ROOT / configured).resolve()
    default = _REPO_ROOT / "backend" / "data" / "vector_store"
    return default if default.is_dir() else None


def _isolate() -> None:
    if os.environ.get("RAG_TEST_NO_ISOLATION") == "1":
        return
    if os.environ.get("RAG_TEST_STORE_ISOLATED") == "1":
        return

    live = _live_persist_dir()
    # 拿不到线上目录时也要隔离：指向空临时目录，杜绝误写仓库内默认路径。
    root = Path(tempfile.mkdtemp(prefix="rag-test-store-"))
    target = root / "vector_store"
    if live is not None and live.is_dir():
        try:
            shutil.copytree(live, target, symlinks=True)
        except OSError:
            target.mkdir(parents=True, exist_ok=True)
    else:
        target.mkdir(parents=True, exist_ok=True)

    os.environ["RAG_PERSIST_DIR"] = str(target)
    os.environ["RAG_TEST_STORE_ISOLATED"] = "1"
    # 副本里残留的旧构建暂存目录没有价值，删掉避免干扰计数类断言。
    for stale in target.glob(".build-*"):
        shutil.rmtree(stale, ignore_errors=True)

    atexit.register(shutil.rmtree, root, ignore_errors=True)


_isolate()
