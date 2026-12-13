# ViralTok HappyWan 标准版

下文从技能目录运行，`R` 指向这一条视频的工作目录。执行器只调用 [HappyWan](https://api.viraltok.ai/models/happywan) 的 `happywan`、`720p`、`9:16`、原生音频，支持同一项目多段生成。接口约定见[创建文档](https://docs.viraltok.ai/zh/api-reference/wan/create-happywan)。

## 报价与授权

```sh
python3 scripts/happywan.py "$R/job.json" quote
```

按公开模型目录 `data.list` 中 `happywan-720p` 的计费项估算 JimiCoin。每段 4–45 秒，按提交的整数秒数计费。报价不上传素材、不读密钥。若只能离线测试，可给 `quote` 追加 `--catalog /path/to/models.json`，文件须是 `GET https://api.viraltok.ai/api/v1/models` 的完整响应。离线报价标记为 `offline`，不作为实时价格。

在已获授权的渠道和额度内执行。若缺少付费授权，给出整条和仅首段两种报价，说明参考图、提示词及选用的音色样本将发送到 ViralTok，询问一次。仅审图、仅报价、遇到未解决的商品或原片冲突时，不运行 submit。账号通过环境变量 `VIRALTOK_API_KEY` 或本地已有的 `$CODEX_HOME/secrets/drama-commerce.env` 中的同名字段读取，禁止把密钥写进任务、分享包或聊天。

## 创建和继续

```sh
python3 scripts/happywan.py "$R/job.json" submit --approve-cost "$CAP"
```

`CAP` 填用户同意的本项目总上限，包含既有订单。提交时重新核对单价和可用余额。第一段下载成功后继续提交其余段，轮询并保存到 `clips/s1.mp4` 等。默认不引入外部音频。图像来自项目 `images/` 下的干净单图。首帧模式只传 `first_frame_url`，参考模式按数组顺序对应 `@图1` 等。不要把分镜拼图或来源视频上传为生成素材。

若要延续同一位主播的声音，可先取首段，再从首段选取一句清楚的独白作为后续音色样本。已授权全片时，无需在两步之间再次请示。先试听，若首段没有适用的对白，省略音色参数。首段模式可取音源，但仅后续 reference 模式会附加样本。

```sh
python3 scripts/happywan.py "$R/job.json" submit --approve-cost "$CAP" --opening-only
python3 scripts/happywan.py "$R/job.json" submit --approve-cost "$CAP" --voice-from "$START" "$LENGTH"
```

`START` 和 `LENGTH` 以秒计。也可将取样选项替换成 `--voice-file audio/approved.mp3`，仅使用明确授权的本地音频。变更语言或多人轮流说话时，按实际场景决定是否需要共用音色。

## 防止重扣

```sh
python3 scripts/happywan.py "$R/job.json" resume
```

- `resume` 仅查询已有任务并下载到本地，不创建新任务。默认单轮最多等待 2400 秒，可传 `--timeout`。到时仍在排队则继续用 resume。
- `happywan/state.json` 保存项目及输入图签名、订单号、预估与实际费用、文件摘要。已有任务禁止挪用到其他版本。重复 submit 会先查回已有段，再对尚未创建的段核价，需保留相同素材、提示词、音色选项及全片总预算。
- 若付费请求中断且无任务号，先在渠道控制台比对提交时间和任务，不能删账本重发。失败或返工先核对结算与新授权。提交中断而部分任务已受理时，即使当前计划已修改，也可以执行 resume 查回历史订单。
