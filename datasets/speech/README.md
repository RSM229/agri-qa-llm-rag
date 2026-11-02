# 粤语 / 客家话 语音采集与文本对齐协议

目标:构建 ≥500 条"方言语音 + 文本对齐"语料(粤语、客家话各不少于 250 条)。

## 现状(本仓库)
- `seed_transcripts.jsonl`:1,120 条待录音文本(粤语 560 + 客家话 560),由农业问答库抽取的标准句,`zh_text` 为标准中文。
- `WSYue-ASR/`(仓库根目录):已含粤语 ASR 模型 SenseVoice-s-Yue / U2PP-Conformer-Yue / Whisper-medium-Yue,用于录音自动转写与对齐质检。
- `speech/models/hakka_ttasr/`:开源的客家话 ASR 模型(Taiwan-Tongues-ASR-CE,Whisper-large-v2 系,支持 `hak`),用于客家话录音粗转写。需 `attn_implementation="eager"` 避免 torch 2.9+/CPU 在 Windows 上的 SDPA 崩溃。
- 短板:尚无真实录音音频;客家话转写需母语者校准。

## 开源底座(路线3:开源语料/模型做底座 + 少量自采对齐)
已用 `scripts/download_dialect_corpus.py` 下载:

| 资源 | 位置 | 内容 | 用途 |
|------|------|------|------|
| 客家话 ASR 模型 | `speech/models/hakka_ttasr/` | Taiwan-Tongues-ASR-CE-pretrained-v1.0(约 3.2GB) | 客家话录音转写(`--asr hakka`) |
| 客家话语料 | `speech/corpora/hakka_ttasr/` | WebDataset .tar(约 1.6GB,5,550 train + 50 test,每段含 wav/txt/json) | ASR 底座训练/评测 |
| 粤语大语料元数据 | `speech/corpora/wenetspeech_yue/` | wenetspeech_yue_meta.jsonl(约 11.3GB,21,800h,含 rover 转写/时长/SNR/来源链接) | 粤语 ASR 底座索引,音频按 `meta_info.link` 拉取 |

**诚实说明(重要)**:
- 客家话语料的转写文本为 **普通话(Mandarin)**,音频路径为 `tts/` 前缀,属于 **TTS 合成语音**,并非真人客家话田野录音;它适合做 ASR 底座预训练/评测,但 **不能代替本项目的客家话农业问答实采**。
- WenetSpeech-Yue 元数据含 21,800 小时粤语的真实语音来源(douyin/bilibili 链接)与高质量转写(rover 投票),音频可按需从链接切段拉取;仓库本体仅下元数据(约 11.3GB),不含音频实体。
- 因此本项目指标"方言录音 ≥250 条(粤/客各)"仍需线下真实采集,开源底座只是补强识别能力、降低录音对齐门槛。

## 音频采集方式(需线下协同)

> 2026-10-28 更新:具体执行步骤见 **`采集执行手册.md`**。原有「照念 seed_transcripts.jsonl」
> 的做法已不推荐——1120 条里唯一问句只有 263 个,且 113 条是带书名号/期号的公文模板句。
> 现改为三档任务包(A 术语 / B 情景提问 / C 剂量),由 `scripts/build_recording_kit.py` 生成。

1. **合作方**:广东省农科院、地方农技站工作人员及其家属(客家话分布于梅州/河源/惠州等地),协助录制。每位合作者录制 50~100 句。
2. **录音要求**:
   - 设备:智能手机即可;安静环境,距离 30~50cm;单声道,采样率 ≥16kHz(WAV/MP3/M4A 均可)。
   - 每条录音只读 1 句,句间停顿 1~2 秒,文件命名 `yue_0001.wav` / `hakka_0001.wav`(对应 id)。
   - 播音文本取自 `seed_transcripts.jsonl` 的 `zh_text`,录前由方言母语者**朗读改译**为当地方言自然口语,填回 `dialect_text`(谁改译、谁复核写入 `dialect_expert`)。
3. **合规**:取得录音者知情同意,保留姓名/方言点/录音日期元数据(见 `recordings/`下台账)。

## 自动对齐与质检(音频到位后)
```bash
# 0) (可选)先下载/确认开源底座
python datasets/speech/scripts/download_dialect_corpus.py --list          # 查看清单
python datasets/speech/scripts/download_dialect_corpus.py --hakka-model   # 客家话 ASR 模型

# 1) 把录音放入 datasets/speech/recordings/
# 2) 用本地粤语 ASR 转写并对齐(未装 funasr 则降级为仅登记)
python datasets/speech/scripts/align_transcripts.py --asr sensevoice
#    客家话录音用开源模型:
python datasets/speech/scripts/align_transcripts.py --asr hakka
# 3) 输出 aligned_transcripts.jsonl,含 cer(字符错误率)
```
- `cer ≤ 0.15` 视为对齐合格;超标条目退回人工校准 `dialect_text`。
- 客家话条目:ASR 粗转 → 客家母语者逐句校准 → 更新 `status=reviewed`。

## 目标对照
| 阶段 | 指标 | 状态 |
|------|------|------|
| 文本种子 | 560 句 × 2 方言(≥500) | ✅ |
| 开源底座(模型/语料) | 客家 ASR 模型 + 客语语料 + 粤语元数据 | ✅ 已下载(路线3) |
| 免训练适配(路A) | 热词 + 术语纠错 + 置信度门槛 | ✅ 2026-10-27 已落地(local_asr.py) |
| 采集工具链 | 任务包生成 / 回收质检 / 任务驱动对齐评测 | ✅ 2026-10-28 已落地(见 `采集执行手册.md`) |
| 粤语录音+对齐 | ≥250 条 | 🔲 待采集(粤语 pilot 60 条包已生成:`kits/yue-only-20261028/`) |
| 客家话录音+对齐 | ≥250 条 | ⏸ 2026-10-28 起暂停,单方言优先(见 `采集执行手册.md` 2.5 节) |
| 方言转写母语校准 | 全部 | 🔲 待合作 |

> 说明:为保证真实性,本项目不伪造音频。开源底座用于补强 ASR 能力,
> 指标口径的技术验证录音仍需线下协同采集后,流水线即刻自动对齐。

## ASR 领域适配(路A,已落地)
见 `backend/app/services/ai/local_asr.py`:
- **热词注入**: `_AGRICULTURE_HOTWORDS`(33条) → 客家话 faster-whisper `initial_prompt`、SenseVoice `generate(hotword=)`(旧版不支持时自动降级);
- **转写后纠错**: `_ASR_CORRECTIONS` 长词优先整词替换(如 草地贪夜鹅→草地贪夜蛾);
- **置信度门槛**: `_ASR_MIN_CONFIDENCE=0.5`, SenseVoice 低置信返回空串供上层提示重说。
- 纠错表目前为种子级样例,**真实录音对齐后**应依据 `aligned_transcripts.jsonl` 中 cer>0.15 的 (asr_text vs 参考) 逐条扩充,勿凭空堆词表。