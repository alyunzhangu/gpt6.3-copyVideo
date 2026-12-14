# 带货视频复刻 · shop-video-remake

给 Codex 一条参考视频和你的商品图，它会按原片的镜头和节奏制作带货短视频。**先看分镜、查报价，无需 ViralTok 密钥。**

## 1. 安装一次

把下面这段发给 Codex，无需打开终端。

```text
请用 $skill-installer 从下面的链接安装技能。
https://github.com/alyunzhangu/gpt6.3-copyVideo/tree/main/shop-video-remake
帮我检查并补齐 Python 3.10+、FFmpeg 和 ffprobe。
确认 FFmpeg 支持 drawtext、xstack、libx264 和字幕烧录。验证安装即可，不下单。
```

如果找不到技能，重启 Codex 再试。

## 2. 上传素材，先看分镜

上传**参考视频和商品图**，再写一句商品介绍。要换人就附人物照，要报价格就写清规格、币种和售价。

把下面的商品和语言换成你的，连同素材一起发给 Codex。

```text
用 $shop-video-remake 复刻这条视频。我的商品是原味夏威夷果，500 克一罐，售价 39.9 元。
用中文口播和中文字幕。先给我看原片和新版的分镜对照图，再报整条视频的费用，暂不生成视频。
```

## 3. 确认后生成视频（付费）

首次生成前，去 [ViralTok 控制台](https://api.viraltok.ai/console) 创建 API Key，确认余额足够。把下面这段发给 Codex。已配置好 `VIRALTOK_API_KEY` 的用户可以直接跳到最后一句。

```text
请用本地文本编辑器打开 ~/.codex/secrets/drama-commerce.env。
如果设置了 CODEX_HOME，就用它代替 ~/.codex。缺少目录或文件就创建。
保留已有配置，缺少 VIRALTOK_API_KEY 时加一行 VIRALTOK_API_KEY=，不要在聊天里显示密钥。
```

在打开的文件里，把密钥粘贴到 `VIRALTOK_API_KEY=` 后面并保存。**不要把密钥发到聊天里。**

确认报价后，把最后这句发到原对话里。

```text
分镜确认。以刚才的整条报价为费用上限，继续生成视频，给我带字幕和无字幕两个版本。
```
