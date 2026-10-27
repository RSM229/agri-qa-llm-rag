#!/usr/bin/env python3
"""获取 IP102 公开病虫害数据集(xpwu95/IP102,CVPR2019)。

IP102 含 75,000+ 张图片 / 102 类害虫(棉铃虫、麦蚜、稻瘟病、稻纵卷叶螟等),
下载后按 classes.txt 映射到 labels/crop_disease_kb.yaml 词表,补足"20+ 病虫害"覆盖。

官方仓库: https://github.com/xpwu95/IP102 (无 GitHub release)
可用下载通道(三选一):
  A. 谷歌网盘(官方主链):  https://drive.google.com/drive/folders/1svFSy2Da3cVMvekBwe13mzyx38XZ9xWo
  B. 阿里云盘(官方镜像):  https://www.aliyundrive.com/s/c5G9scSGyak
  C. Kaggle 镜像:         kaggle datasets download -d rtlmhjbn/ip02-dataset  (约 3GB,无需科学上网)

用法:
  python download_ip102.py --help
  python download_ip102.py                          # 打印获取指引
  python download_ip102.py --kaggle                 # 自动安装 kaggle CLI 并下载(需 kaggle 账户令牌)
  python download_ip102.py --local <zip路径>        # 本地已下载时,直接走整理流程
"""
import argparse
import os
import shutil
import subprocess
import sys
import urllib.request

OUT_DIR_DEFAULT = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "sources", "ip102"))
KAGGLE_DATASET = "rtlmhjbn/ip02-dataset"

INFO = f"""\
IP102 官方仓库: https://github.com/xpwu95/IP102 (CVPR2019,CC BY)
  - 官方下载(需登录,科学上网):
      谷歌网盘: https://drive.google.com/drive/folders/1svFSy2Da3cVMvekBwe13mzyx38XZ9xWo
      阿里云盘: https://www.aliyundrive.com/s/c5G9scSGyak
  - Kaggle 镜像(约 3GB):
      kaggle datasets download -d {KAGGLE_DATASET}
  - 下载后将 zip 放到: {OUT_DIR_DEFAULT}
    然后运行: python download_ip102.py --local <zip路径>
"""


def probe(url: str) -> None:
    print(f"[探测] {url}")
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as resp:
            print(f"  状态码: {resp.status}; Content-Length={resp.headers.get('Content-Length')}")
    except Exception as e:  # noqa: BLE001
        print(f"  不可直连(正常,该源需登录/科学上网): {e}")


def via_kaggle(out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    import shutil
    installed = shutil.which("kaggle") is not None
    if not installed:
        try:
            import importlib.util
            installed = importlib.util.find_spec("kaggle") is not None
        except ImportError:
            installed = False
    if not installed:
        print("[安装] 未检测到 kaggle CLI,尝试 pip 安装 ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-U", "kaggle"])
    print("[认证] 需要 Kaggle 令牌: https://www.kaggle.com/settings -> API -> Create New Token")
    print("       将 kaggle.json 放到 %USERPROFILE%\\.kaggle\\kaggle.json 后重试本命令。")
    if not os.path.exists(os.path.join(os.path.expanduser("~"), ".kaggle", "kaggle.json")):
        print("[失败] 未找到 kaggle.json,请先配置令牌后重试。")
        return ""
    cmd = [sys.executable, "-m", "kaggle", "datasets", "download", "-d",
           KAGGLE_DATASET, "-p", out_dir, "--unzip"]
    print(f"[下载] {' '.join(cmd)}")
    subprocess.check_call(cmd)
    zip_path = os.path.join(out_dir, f"{KAGGLE_DATASET.split('/')[1]}.zip")
    return zip_path if os.path.exists(zip_path) else out_dir


def prep_local(zip_path: str, out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    print(f"[本地整理] 解压 {zip_path} -> {out_dir}")
    import zipfile
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(out_dir)
    print("[完成] 已解压。下一步:运行 IP102 类名到中文词表映射脚本生成 ip102_manifest.jsonl")
    return out_dir


def main() -> None:
    ap = argparse.ArgumentParser(description="IP102 数据集获取与整理")
    ap.add_argument("--kaggle", action="store_true", help="通过 Kaggle 镜像自动下载")
    ap.add_argument("--local", default="", help="本地已下载的 zip 路径")
    ap.add_argument("--out", default=OUT_DIR_DEFAULT)
    args = ap.parse_args()

    if args.local:
        prep_local(args.local, args.out)
        return
    if args.kaggle:
        via_kaggle(args.out)
        return
    print(INFO)


if __name__ == "__main__":
    main()