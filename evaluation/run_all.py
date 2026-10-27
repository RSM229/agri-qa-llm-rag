"""P2 评测体系主入口:依次运行 QA / 图像 / ASR 评测并生成统一报告。

用法:
  python -m evaluation.run_all --skip-image --skip-asr   # 只跑 QA(离线最快)
  python -m evaluation.run_all                            # 跑全部(图像/ASR 较耗时)
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def run(module_args, env_extra=None):
    cmd = [sys.executable, "-m"] + module_args
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    print(f"\n>>> {' '.join(module_args)}\n")
    proc = subprocess.run(cmd, cwd=ROOT, env=env, text=True)
    return proc.returncode


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-qa", action="store_true")
    ap.add_argument("--skip-image", action="store_true")
    ap.add_argument("--skip-asr", action="store_true")
    ap.add_argument("--qa-sample", type=int, default=200)
    ap.add_argument("--image-epochs", type=int, default=4)
    ap.add_argument("--image-max-per-class", type=int, default=400)
    ap.add_argument("--asr-sample", type=int, default=8)
    args = ap.parse_args()

    proxy = {"HTTPS_PROXY": "http://127.0.0.1:7890",
             "HTTP_PROXY": "http://127.0.0.1:7890",
             "PYTHONIOENCODING": "utf-8"}

    if not args.skip_qa:
        run(["evaluation.qa_eval", "--sample", str(args.qa_sample)], proxy)

    if not args.skip_image:
        run(["evaluation.image_eval",
             "--epochs", str(args.image_epochs),
             "--max-per-class", str(args.image_max_per_class)], proxy)

    if not args.skip_asr:
        # ASR 已下载模型/语料,离线运行
        run(["evaluation.asr_eval", "--sample", str(args.asr_sample)],
            {"PYTHONIOENCODING": "utf-8"})

    print("\n>>> 生成统一报告\n")
    subprocess.run([sys.executable, "-m", "evaluation.generate_report"],
                   cwd=ROOT, env=dict(os.environ, **proxy), text=True)


if __name__ == "__main__":
    main()
