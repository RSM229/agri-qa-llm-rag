FROM python:3.10-slim

WORKDIR /app

# 安装系统依赖
# libgl1 / libglib2.0-0 等是 opencv-python 的运行时依赖 (ultralytics YOLO 需要),
# 缺了会报 "ImportError: libGL.so.1: cannot open shared object file"。
# slim 基础镜像不含图形库, 必须显式安装。
# espeak-ng 是纯本地语音合成 (TTS) 引擎: 容器内无法用 Windows SAPI,
# 离线中文发音依赖它; 缺了 /api/chat/audio/synthesize 会失败。
# 坑: 基础镜像用的是 Debian 官方源 (deb.debian.org), 在本机网络环境下 apt 会长时间
# 卡在下载 (实测 35 分钟仍未完成), 与 Docker Hub 直连不通是同源问题。故先换成
# 清华镜像并强制 IPv4 + 重试。
RUN set -eux; \
    if [ -f /etc/apt/sources.list.d/debian.sources ]; then \
        sed -i 's|http://deb.debian.org/debian-security|https://mirrors.tuna.tsinghua.edu.cn/debian-security|g; s|http://deb.debian.org/debian|https://mirrors.tuna.tsinghua.edu.cn/debian|g' /etc/apt/sources.list.d/debian.sources; \
    fi; \
    if [ -f /etc/apt/sources.list ]; then \
        sed -i 's|http://deb.debian.org/debian|https://mirrors.tuna.tsinghua.edu.cn/debian|g' /etc/apt/sources.list; \
    fi; \
    printf 'Acquire::ForceIPv4 "true";\nAcquire::Retries "5";\n' > /etc/apt/apt.conf.d/99local

RUN apt-get update && apt-get install -y \
    gcc \
    default-libmysqlclient-dev \
    pkg-config \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    espeak-ng \
    libsndfile1 \
    ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# 复制依赖文件
# requirements.lock.txt 是完整环境快照（131 包），requirements.txt 只保留 11 个直接依赖。
# 必须按 lock 安装：requirements.txt 与真实环境严重脱节（缺 httpx / python-multipart /
# openai / pdfplumber / alembic 等，fastapi、pydantic 主版本也不同），只按它构建会得到
# "build 成功但起不来"的镜像。详见 requirements.lock.txt 顶部说明。
COPY requirements.txt requirements.lock.txt ./

# 先装 CPU 版 PyTorch (BGE 向量化 / MobileNetV3 分类 / YOLO 检测共用)。
# 必须显式指定 CPU 源: 默认 PyPI 的 Linux wheel 是 CUDA 版, 会带入数 GB 的
# nvidia-* 依赖 (实测镜像因此膨胀到 10GB), 而本服务全部在 CPU 上推理。
# 坑: 单用 --index-url 指向该源会失败 —— 它无法提供 jinja2 / typing-extensions
# 这类纯 Python 依赖 (报 "inconsistent Name: expected 'jinja2', but metadata has
# 'Jinja2'"), 必须用 --extra-index-url 兜底 PyPI。版本写 "+cpu" 可确保只匹配
# CPU 源里的包, 不会被 PyPI 的同版本 CUDA wheel 抢走。
RUN pip install --no-cache-dir \
      --index-url https://download.pytorch.org/whl/cpu \
      --extra-index-url https://pypi.tuna.tsinghua.edu.cn/simple \
      torch==2.14.0+cpu torchvision==0.29.0+cpu

# 安装其余Python依赖 (torch 已满足版本约束, 不会被重复安装成 CUDA 版)
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.lock.txt

# 校验向量检索链路的两块基石, 缺任何一块都会让 RAG 静默退化为纯大模型作答:
#   - sentence-transformers: 直接依赖, retriever 用它编码查询
#   - datasets: 它并非显式依赖, 但 sentence_transformers 在 model_card.py 顶层就
#     `from datasets import Dataset`, 缺包会让整包导入失败, 报错还被 retriever 吞成
#     "sentence-transformers not installed", 排查时极易误判。
# 放在这里做构建期断言: 依赖缺失直接让 build 失败, 而不是上线后才发现检索不可用。
RUN python -c "import datasets, sentence_transformers, transformers, httpx; \
print('deps ok', datasets.__version__, sentence_transformers.__version__, transformers.__version__)"

# 本地病虫害检测 (Ultralytics YOLO11) —— 本地图像识别的检测通道。
# 必须同时约束 opencv 与 numpy: ultralytics 默认会拉 opencv-python 5.x, 而它强制
# numpy>=2; numpy 2 与 scikit-learn 1.3.2 的 C 扩展 ABI 不兼容, 容器启动即崩溃
# (ValueError: numpy.dtype size changed, may indicate binary incompatibility),
# 进而拖垮 transformers 导入与整个应用。故把 opencv 降到 4.x、numpy 锁回 1.26.4。
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
      ultralytics==8.4.149 "opencv-python<5" "numpy==1.26.4"

# 本地语音识别 (FunASR) —— 方言识别全离线运行的关键。
# 坑一: funasr 声明依赖 torchaudio, 但 PyTorch CPU 源里 torchaudio 最高只到 2.11,
#       而本镜像的 torch 是 2.14, 版本无法配对 (镜像里也没有 nvidia-* 的 CUDA 运行时),
#       所以用 --no-deps 装 funasr, 只手工补推理真正用到的依赖。
# 坑二: 不加约束装 funasr 会顺带拉入 jupyter / jpype / umap-learn / scikit-image 等
#       与推理无关的重型依赖, 镜像会再膨胀数 GB, 故用白名单方式显式安装。
# 音频解码走 librosa + soundfile (镜像已装 libsndfile1, 支持 wav/mp3, 覆盖小程序录音)。
# ffmpeg 也一并装上: funasr 的解码后端优先用 ffmpeg, 缺了会退回 torchaudio (不可用)。
# 另需三个 funasr 运行时依赖, 缺任何一项 SenseVoice 都无法推理 (逐个踩出来的):
#   - rapidfuzz         : sense_voice 模型类注册时导入, 缺了模型加载直接失败
#   - kaldi-native-fbank: fbank 特征提取后端 (torchaudio 的替代, 无 torch 依赖)
#   - torch_complex     : 前端特征处理
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
      funasr --no-deps \
    && pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
      librosa soundfile scipy sentencepiece pyyaml kaldiio jaconv editdistance \
      pydub modelscope hydra-core omegaconf rapidfuzz torch_complex kaldi-native-fbank \
      "numpy==1.26.4" "opencv-python<5"

# 本地客家话 CPU INT8 推理，权重由宿主机挂载，不打入镜像。
COPY requirements-asr.txt ./
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple \
      -r requirements-asr.txt

# 复制应用代码
COPY . .

# 创建必要目录
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/data/vector_store /app/data/knowledge_base /app/uploads \
    && chown -R app:app /app/data /app/uploads /home/app
ENV HOME=/home/app
USER 10001:10001

# 暴露端口
EXPOSE 8000

# 启动命令
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
