# 本地剪辑与交付

`R` 为项目绝对路径，以下命令从技能目录运行。需 Python 3.10+、含 libx264 的 FFmpeg 和 ffprobe，烧字幕另需 libass。脚本依次查找 `FFMPEG` / `FFPROBE` 环境变量、PATH、`${CODEX_HOME:-$HOME/.codex}/runtime/drama-commerce/bin`。

## 先核对声画

1. 把下载的原始片段保存在 `$R/clips/s1.mp4`、`s2.mp4` 等路径，编号对应 `job.json` 的 `segments[].id`。按 30 帧/秒时间线处理 `[start,end)`，每段默认用完整素材，变速对齐目标帧数。画面居中裁成竖屏，复查两边是否裁到商品和手。
2. 逐段听实际口播。数字、币种、量词、否定词和尾音优先核验。模型多说一句、两个说话人混淆、无声参考需要本地配音时，把修正后的**完整段音轨**（含需要保留的环境声）放入 `$R/audio/sN.wav`。此文件自动替换第 N 段原声，并按整段目标时长调速，建议先剪成目标长度。没有替换 WAV 时默认使用片段音轨。素材本身没有音轨时，先配音或按用户意图保留静音，不能把意外丢失的口播当成合格输出。
3. 仅当需要无声段时，可按该段 `(end-start)/30` 秒提供同长静音。以下示例生成 4 秒静音，不覆盖已有 WAV。

```sh
mkdir -p "$R/audio"
"${FFMPEG:-ffmpeg}" -n -f lavfi -i anullsrc=r=48000:cl=stereo -t 4 -c:a pcm_s16le "$R/audio/s1.wav"
```

## 可选的镜内精调

运行 `python3 scripts/match_cuts.py "$R/job.json"`，生成 `cuts.proposed.json`。只对切点数一致且变速适中的片段给建议，无法匹配的段保留整段调速。看实际画面，复核后由代理采用或合并到 `cuts.json`，避免覆盖已做的手动修正。

当一个生成片段含多个硬切，先检查**实际生成素材**的切点。可在 `$R/cuts.json` 记录帧映射，未列的片段仍整段调速。以下示例把第 2 段的前 64 帧调成 77 帧，后 201 帧调成 257 帧，合计 334 帧。

```json
{"2": [[0,64,77],[64,265,257]]}
```

三列为源片段起始帧、源片段结束帧（不含）、输出帧数。前两列使用每个下载片段独立的原帧率和从 0 开始的帧号。第三列统一按 30 fps，各段合计应等于该段的 `end-start`。镜内映射只改画面，声音仍整段调速。若需要同步裁切音轨，先制作对应 WAV，并复核口型。

## 本地语音与字幕

`transcribe.py` 可用 `--backend mlx` 或 `--backend faster`，`--python` 与 `--model` 可指定已有的 MLX Whisper 或 faster-whisper 解释器及本地模型目录。传 `--language auto` 识别原片；成片指定口播语言代码，例如 `en-US`。输出前缀对应词级时间 JSON 和草稿 SRT。可用 `--prompt` 提示生僻商品名，核实同音字、币种与实际报价。工具不联网下载模型。若不可用，用视频理解工具逐段回听，按实际讲话时间制作字幕。

## 合片、字幕、验证

```sh
python3 scripts/finish.py "$R/job.json"
# 先听 final/clean.mp4，按成片时间校对 UTF-8 SRT。示例使用已安装的中文字体。
python3 scripts/finish.py "$R/job.json" --srt "$R/audio/checked.srt" --font "Hiragino Sans GB"
```

字幕时间应严格递增、互不重叠且不超出总时长。语言取 `subtitle_language`，其次取 `language`。按需通过 `--font` 传入目标语言的字体家族名，`--font-dir` 传入本地 TTF、OTF 或 TTC 所在目录。检查长句、重音符、从右向左书写及换行效果。

交付 `final/clean.mp4`。传入字幕后另交付 `final/captioned.mp4` 与 `final/captions.srt`。脚本做响度衔接、限峰和短淡入淡出，完整解码核验后替换对应输出文件。核对 `final/verify.json` 的本轮输出列表、帧数、音视频时长与编码。重跑不带字幕时，不要误交前一次遗留的字幕版。合片后重新检查实际首尾画面、转场、标签、价格、口播和字幕，发现问题仅调整本地素材及对应配置。
