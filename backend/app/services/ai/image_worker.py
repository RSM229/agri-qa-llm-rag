"""Run native image inference in disposable processes with a hard deadline."""
import importlib
import inspect
import multiprocessing
import pickle
import tempfile
import threading
from functools import wraps
from pathlib import Path

_slots = threading.BoundedSemaphore(2)


def _execute(module, name, args, kwargs, destination):
    try:
        # Match the application entrypoint's Windows native-library import order.
        try:
            import torch  # noqa: F401
        except ImportError:
            pass
        function = inspect.unwrap(getattr(importlib.import_module(module), name))
        result = function(*args, **kwargs)
    except Exception as exc:
        result = {"success": False, "error": f"图片推理失败: {type(exc).__name__}"}
    with open(destination, "wb") as output:
        pickle.dump(result, output)


def bounded_image_inference(function):
    @wraps(function)
    def run(*args, **kwargs):
        # Nested classifier/YOLO/GradCAM calls share the outer process deadline.
        if multiprocessing.current_process().name == "agri-image-worker":
            return function(*args, **kwargs)
        from app.config import settings
        if not _slots.acquire(blocking=False):
            return {"success": False, "error": "图片推理服务繁忙，请稍后重试"}
        process = None
        try:
            with tempfile.TemporaryDirectory(prefix="agri-image-") as directory:
                destination = str(Path(directory) / "result.pkl")
                process = multiprocessing.get_context("spawn").Process(
                    target=_execute, name="agri-image-worker", daemon=True,
                    args=(function.__module__, function.__name__, args, kwargs, destination))
                try:
                    process.start()
                    process.join(settings.IMAGE_INFERENCE_TIMEOUT)
                    if process.is_alive():
                        return {"success": False, "error": "图片推理超时，请稍后重试"}
                    if process.exitcode != 0 or not Path(destination).is_file():
                        return {"success": False, "error": "图片推理进程异常退出"}
                    with open(destination, "rb") as source:
                        return pickle.load(source)
                finally:
                    if process.pid is not None:
                        if process.is_alive():
                            process.terminate()
                            process.join(2)
                        if process.is_alive():
                            process.kill()
                            process.join()
                        process.close()
        finally:
            _slots.release()
    return run
