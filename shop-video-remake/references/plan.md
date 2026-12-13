# 时间线与视频提示词

`workflow.py init` 复制素材到新项目并写入 `source.json` 与 `job.json`。候选切点按 FFmpeg 场景差异检测，默认阈值 0.26，可用 `--threshold` 修改。`workflow.py scan VIDEO` 对任意视频只读检测，不分配项目。这里的帧统一映射到 **30 fps**，起帧包含，止帧不包含；不要直接当作 24 fps 下载片段的帧号。

## 三种不同的分组

- `source.json.cuts` 保存视觉硬切候选。结合原声和相邻图片，识别同机位跳切、甩镜、特效、循环闪帧等。音频跨切时标明同一句从哪一镜接入。
- `job.json.beats` 描述新版审图动作，每项一张独立图。按时间接续覆盖 0 到 `frames`。动作间不切镜就设 `cut=false`。整段用一张起始图时，将动作步骤都写在一个 `motion` 中，`sample` 选最接近起始动作的原片帧。
- `segments` 是实际付费片段。多个很短的动作可以在一个生成片段内按时间硬切。同一镜头内不同图片用连续运镜连接。用户要求一镜到底时，不要把同一长镜拆为多次生成后假称无切；超过模型单次时长，先说明取舍。

## 编辑方法

用户只提供商品、人物、参考视频和介绍，按需指定地区、语言、场景、售价和交付阶段。代理负责下面所有字段，不能把抄原声、填分镜或解释改动的工作转给用户。先从视频核实 `source_language`，可在建档时使用 `--source-language`。原声、目标口播与字幕语言分别记录。只改字幕时，口播语言沿用原声。

### 默认按原句执行

- 每个动作记录 `camera`（机位、景别、运镜）、`motion`（动作方向和先后）、`speaker` 和 `source_line`（该时间段实际听到的原话）。环境声、脆响、停顿记入 `sound`。没有对白时原句写空字符串，未听清保留 `null` 继续核实。开头的吸引点、价格对比、揭晓、转场和收尾跟原片核对。按实际内容处理，不给无剧情的产品片硬加人物。
- 同语种、原话适用时，`line` 留空即可逐字沿用 `source_line`。例如“嗯，越嚼越香。”在适用的试吃片中保留原句，不加教程或推销词。原话涉及旧产品、报价、未经证实的承诺或目标市场暂不适用的信息，先处理再编译。修改时把最小替换后的完整原句写入 `line`，将依据写在 `change_reason` 中，例如“同款换成罐装，统一量词”。确须删句时用 `omit_line=true` 并写明原因。整片无口播用 `language=und`。
- 跨语言时逐句填入自然等义的 `line`，标记“翻译”及事实调整的依据。审核时对照两列，检查有没有添词、改变说话人、把反差提前或重复跨镜的半句话。只有目标口播进视频提示词，原话对照留在本地。
- 用户要求重写、改镜头或改时长时，只修改指定部分，并在项目里记下依据。保留其余原句与机位。例图里的场景、品类、报价和人数都不作为固定默认值。

```json
{
  "market": "US",
  "source_language": "zh-CN",
  "language": "en-US",
  "subtitle_language": "es-US",
  "relationship": "一位主播对镜头向观众分享，没有第二位说话人",
  "continuity": "同一名成年女子和深绿衬衣，沿用参考照片中黑盖透明方罐的原标。画面采用自然日光。",
  "voice": "一位成年女性，轻快自然的美式英语，直接对镜，台词结尾留半拍",
  "issues": [],
  "beats": [
    {"start":0,"end":210,"sample":5,"cut":true,"action":"试吃开场","camera":"正面平视，固定近景","motion":"先咬一口再举起整罐，最后倾罐","sound":"咬碎声后再开口","speaker":"女主播","source_line":"我以为就给一罐。竟然是两罐？","line":"I thought I was getting one jar. There are two?","change_reason":"翻译为美式英语","image":"images/01.png"},
    {"start":210,"end":287,"sample":241,"cut":true,"action":"托篮特写","camera":"斜俯拍近景","motion":"左手把藤篮端近镜头","speaker":"同一人画外音","source_line":"你看这几颗多大。","line":"Look at the size of these.","change_reason":"翻译为美式英语","image":"images/02.png"}
  ]
}
```

示例为局部字段，不要用它覆盖整个项目。`action` 是总图上的短名称，`motion` 写动作顺序、景别和声音。`line` 只写实际说的话，没说话用空字符串。保留 `issues` 直到冲突通过用户选择或确切材料解决。自动提示词使用 `continuity` 和 `voice` 保持外观和音色。生图时根据动作另写提示词，明确每张输入的用途，优先同角度实物细节与人物特征，保存到该行 `image`。

```sh
python3 scripts/board.py "$R/job.json" --mode source
python3 scripts/workflow.py plan "$R/job.json"
python3 scripts/board.py "$R/job.json" --mode compare
python3 scripts/board.py "$R/job.json" --mode new
```

初始候选每个真实切点各占一行。原片取样最好在改写前生成。静态 JPG 在 `review/`，按时间从左到右、从上到下排列。字体缺字时指定 `--font` 指向支持该语言的字体文件，或设 `BOARD_FONT`。审图时只给总图和必要说明。保留用户确认的开场图数。画面不够 16 格时，优先拆开有区分的动作，禁止重复同一张凑数。

## 分段与合片

`plan` 在硬切处自动分组，优先约十秒。片段时长取整，最短 4 秒、最长 45 秒。按帧比例把每个动作换算成片段内的秒数，编译提示词。每项要填 `action`，否则该段提示词留空。首帧模式严格一张图。多图按 `@图1` 等编号。需要音色参考的后续单图可在该动作设 `reference_mode=true` 后规划。初次提交后保持计划不变。

新项目自动启用 `remake_version=2`。补充调度要求写入 `segments[].direction`，不要在该处另写台词。只修改台词、动作细节或调度后运行 `python3 scripts/workflow.py compile "$R/job.json"`，保留图序、边界与计费秒数。修改分段、图片或动作顺序时重新 `plan --replace`。直接改编译结果会在 `check --ready` 被发现。旧版已提交任务继续用原计划查询，不重编、不重下。

指定片段边界时，`--ends` 输入每段终点帧，必须恰好是动作边界，最后一项等于总帧数。需要跨动作拆段时先拆对应口播和动作。可选 `--seconds` 给每段的实际生成秒数，缓解尾句太赶。以下仅为 59.60 秒项目的示例。已存在计划时 `--replace` 会重新编译提示词，先保留改稿。

```sh
python3 scripts/workflow.py plan "$R/job.json" --ends 205,539,850,1214,1508,1788 --seconds 7,11,10,12,10,10 --replace
```

需要把开场一镜单独作为首帧任务时，在第一行写 `"standalone": true`。自动分段会把该动作单独保留。不要将标明 `cut=false` 的连续动作拆到两个生成任务。确因时长限制且用户同意分段接续时，才在接续行写 `allow_split=true` 并指定边界。

生成前 `check --ready` 核实时间连续、媒体有效、范围和图序。商品真实性、语言和台词节奏仍由代理检查。生成后用下载片段**自身帧号**检查实际切点，再写 `cuts.json`，按[合片说明](finish.md)制作。

