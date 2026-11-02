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
    # 默认 None = 不传该参数,由 image_eval 自己的默认值决定(单一真相源)。
    # 此前这里硬编码 default=4 而 image_eval 是 3,同一套评测从两个入口跑会
    # 得到不同数字 —— 而 epochs 恰好是图像准确率的主要变量(实测 3 轮 77.99%、
    # 未收敛),这类分叉会让"文档数字复现不出来"却查不出原因。
    ap.add_argument("--image-epochs", type=int, default=None,
                    help="默认沿用 image_eval 的 --epochs 默认值(避免两入口不一致)")
    ap.add_argument("--image-max-per-class", type=int, default=None,
                    help="默认沿用 image_eval 的 --max-per-class 默认值")
    ap.add_argument("--asr-sample", type=int, default=8)
    args = ap.parse_args()

    proxy = {"HTTPS_PROXY": "http://127.0.0.1:7890",
             "HTTP_PROXY": "http://127.0.0.1:7890",
             "PYTHONIOENCODING": "utf-8"}

    failures = []
    if not args.skip_qa:
        failures.append(run(["evaluation.qa_eval", "--sample", str(args.qa_sample)], proxy))

    if not args.skip_image:
        # 只在用户显式指定时才透传,否则交给 image_eval 自己的默认值
        # (不可 str(None) 透传,否则子进程 argparse 会因非法整数报错)
        img_args = ["evaluation.image_eval"]
        if args.image_epochs is not None:
            img_args += ["--epochs", str(args.image_epochs)]
        if args.image_max_per_class is not None:
            img_args += ["--max-per-class", str(args.image_max_per_class)]
        failures.append(run(img_args, proxy))

    if not args.skip_asr:
        # ASR 已下载模型/语料,离线运行
        failures.append(run(["evaluation.asr_eval", "--sample", str(args.asr_sample)],
            {"PYTHONIOENCODING": "utf-8"}))

    if any(failures):
        print("[eval] 子任务失败，不生成可能混用旧产物的统一报告")
        return 1

    print("\n>>> 生成统一报告\n")
    report = subprocess.run([sys.executable, "-m", "evaluation.generate_report"],
                            cwd=ROOT, env=dict(os.environ, **proxy), text=True)
    return 0 if report.returncode == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
