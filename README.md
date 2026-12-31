<div align="center">

<img src="docs/images/banner.gif" alt="AI 弹幕生成器：给视频、小说、漫画生成以假乱真的弹幕" width="100%" />

<h1>AI 弹幕生成器 · AI Danmaku Generator</h1>

<h3>一句话，给视频、小说、漫画配上一屏以假乱真的弹幕</h3>

<p>
  <a href="#效果预览">效果预览</a> ·
  <a href="#安装">安装</a> ·
  <a href="#快速开始">快速开始</a> ·
  <a href="#在代码里调用">代码调用</a> ·
  <a href="#工作流程">工作流程</a> ·
  <a href="#免责声明">免责声明</a>
</p>

<p>
  <a href="https://github.com/HoneyMeta/ai-danmaku-generator/stargazers"><img src="https://img.shields.io/github/stars/HoneyMeta/ai-danmaku-generator?style=flat-square&logo=github&color=yellow" alt="Stars" /></a>
  <a href="https://github.com/HoneyMeta/ai-danmaku-generator/releases"><img src="https://img.shields.io/github/v/release/HoneyMeta/ai-danmaku-generator?style=flat-square&color=blue" alt="Release" /></a>
  <a href="https://github.com/HoneyMeta/ai-danmaku-generator/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/HoneyMeta/ai-danmaku-generator/ci.yml?branch=main&style=flat-square&label=CI" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/Agent%20Skill-Claude%20Code%20%7C%20Codex%20%7C%20OpenCode-FB7299?style=flat-square" alt="Agent Skill" />
  <a href="LICENSE"><img src="https://img.shields.io/github/license/HoneyMeta/ai-danmaku-generator?style=flat-square" alt="License" /></a>
</p>

<p>
  <a href="README.md"><img src="https://img.shields.io/badge/简体中文-155EEF?style=flat-square" alt="简体中文" /></a>
  <a href="README.en.md"><img src="https://img.shields.io/badge/English-d9d9d9?style=flat-square" alt="English" /></a>
</p>

</div>

**AI 弹幕生成器（ai-danmaku-generator）** 是一个开源的弹幕生成工具，用大模型自动给视频生成 B 站风格的滚动弹幕，给小说生成段评，给漫画生成弹幕。把一段视频、一部小说或一册漫画交给它，它会先看懂剧情、找出名场面，再模拟一群性格各异的网友：笑点低的路人、毒舌的吐槽役、逢人就磕的 CP 粉、帮你捋剧情的课代表、刷屏复读的复读机……他们带着有烟火气的网名和当下的热梗，在名场面刷屏，在平淡处安静，在高能前提醒「前方高能」。

它首先是一个 Agent Skill：在 Claude Code、Codex、OpenCode 里一句话就能用，不需要 API Key。它也是一个 Python 库：配上任意大模型的 Key，三行代码接进你自己的产品。输出 JSONL、B 站 XML、ASS 字幕、播放器 JSON，还有带弹幕的截图和一份 HTML 报告，也可以直接导出压好弹幕的 MP4。弹幕默认写中文，也可以写[英文或日文](#英文和日文弹幕)。

<p align="center">
  <img src="docs/images/video-wall.jpg" alt="Big Buck Bunny 配上弹幕后的截图墙" width="100%" />
</p>

---

## 让每一部作品都有一屏热闹的弹幕

有趣的弹幕能把一部平淡的片子变得好看，也能让一章小说的段评区比正文还热闹。可是用户量不大的视频站、小说 App、漫画平台，内容做得再好，弹幕区和评论区常常是空的，新读者点进来，第一眼看到的就是冷清。

**一句话交给 AI 助手，视频、小说、漫画都能配**

在 Claude Code 或 Codex 里说一句「帮我给 F:\video\demo.mp4 生成弹幕」，助手会装好依赖、抽帧看画面、读字幕、写弹幕、出报告。小说按段落生成段评，漫画按页生成弹幕，长片也会切成小包一包一包处理，中断了可以接着做。

**像真的一样：网友有人设，网名有烟火气，梗是当下的**

18 种网友人设，各有各的说话方式和长短习惯。网名由词库和真实命名习惯组合生成：「芝士焗番薯」「bili_47706270938」「凉宫春日厨」「减肥失败的刺猬」。梗库内置近 400 条常青梗，生成前还会按圈层去网上采一轮最新热梗，新梗带有效期，过期自动下架。

**节奏由代码掌控：名场面刷屏，高能前有人预警**

什么时候刷屏、谁在说话、说哪类话，不交给大模型随口编，而是由规划器按剧情曲线来定：爆点后几秒密度冲高，名台词被几十人复读，二刷的人提前刷「前方高能」，片头有人喊「前排」，片尾有人刷「完结撒花」。情绪也跟着剧情走：「泪目」等感人的那一秒到了才刷，刀子落下之后没人哈哈哈。大模型（或你的 AI 助手）只负责把每个网友那一句话写得像人。

**已经有一些弹幕？只补差的那部分**

视频已经有一批真实弹幕，可以把 B 站 XML（或 ArtPlayer、DPlayer 的 JSON、本工具的 JSONL）交给它。真实弹幕算进密度，按剧情曲线逐段补差额：冷清的名场面补上去，已经刷满的地方一条不加；真实弹幕已经够多就一条都不补，并直接告诉你。新弹幕会有人去回复真实弹幕，长句也不会和旁边的真实弹幕撞车。导出时可以只要新弹幕，也可以和真实弹幕合成一份，真实弹幕原样保留。

**拿来就能用：主流格式、截图和报告**

B 站 XML 拖进弹弹play、PotPlayer 就能看。ASS 字幕挂上任何播放器都行。想直接发出去，就导出压好弹幕的 MP4；想自己剪，就导出透明背景、只有弹幕的视频，叠在原片上。ArtPlayer、DPlayer 的弹幕数据可以直接接到网页播放器。另外会自动挑出名场面后一两秒、弹幕最满的瞬间合成截图，并生成一份 HTML 报告，带在线预览、密度曲线和逐段明细。

## 我们在哪些地方做得不一样？

### 1. 不让大模型一口气「编」弹幕

直接让大模型「给这段视频写 100 条弹幕」，得到的往往是一串工整的剧情复述，时间轴也是均匀撒的，一看就是假的。学界的研究（LOLGORITHM 等）也发现，直接提示得到的多半是「风格化的摘要」。我们把工作拆开：

- 理解：抽帧拼成联系表，配合字幕交给模型，记录每个片段的剧情、情绪和爆点。
- 规划：由代码决定密度曲线、刷屏、复读和预警。
- 写作：最后才让模型按「这个网友、这一秒、这种意图、大约几个字」逐条写。

### 2. 写弹幕的是「网友」，不是 AI

每条待写的弹幕都带着具体的人设、意图、字数和上下文，有的还带着可用的梗（不贴合画面就不用）或要回复的楼上。写完后再过一道质检，专门拦截「AI 腔」：书面语、在描述画面、复述剧情、字数超标的都会被打回重写。笑声、复读、打卡这类低信息量的弹幕直接由规则生成，既省 Token，又更像真的。

### 3. 梗分三层，热梗会过期

- **常青梗**：放到哪年都能用，内置在库里。
- **当下热梗**：每次生成前按圈层（二次元、游戏、影视、体育……）采集，带热度和有效期。
- **作品内的梗**：角色外号、名台词复读，从作品理解里来。

新梗的占比有上限（默认 12%），整屏都是新梗反而像营销号。

### 4. 不需要 Key 也能用，接进产品也只要一行代码

在 AI 助手里使用时，看图、理解、写弹幕都由助手自己完成，不需要任何 API Key。要批量处理或者接进自己的系统，就用 Python 库或命令行。支持 Claude（官方 SDK）以及 DeepSeek、通义千问、豆包、智谱 GLM、Gemini、Kimi、OpenRouter、硅基流动、Ollama 等任意 OpenAI 兼容接口。

---

## 效果预览

以下截图取自开源短片 [Big Buck Bunny](https://peach.blender.org/)（© Blender Foundation，CC BY 3.0）和项目自带的示例小说《修仙界外卖员》：

| | |
|---|---|
| ![视频截图：名场面刷屏](docs/images/shot-1.jpg) | ![视频截图：复仇开始](docs/images/shot-2.jpg) |
| **名场面刷屏**：爆点后几秒弹幕密度冲高 | **人设各异**：吐槽、玩梗、考据、复读同屏出现 |
| ![小说段评](docs/images/novel.jpg) | ![HTML 报告](docs/images/report.png) |
| **小说段评**：按段落生成，带点赞数，热评在前 | **HTML 报告**：在线预览、密度曲线、逐段明细 |

---

## 安装

在 Claude Code、Codex、OpenCode 等 AI 编程助手中直接发送：

```text
帮我安装 https://github.com/HoneyMeta/ai-danmaku-generator
```

或者用 skills CLI：

```bash
npx skills add HoneyMeta/ai-danmaku-generator
```

也可以手动把仓库里的 `danmaku/` 文件夹复制到助手的技能目录：

| 助手 | 技能目录 |
|---|---|
| Claude Code | `~/.claude/skills/` |
| Codex | `~/.agents/skills/` |
| OpenCode | `~/.config/opencode/skills/` |

依赖只有 Pillow 和 imageio-ffmpeg（自带 ffmpeg），助手第一次运行时会自动检查并安装。漫画是 PDF 时另外需要 `pip install pypdfium2`。

## 快速开始

### 在 AI 助手里使用（不需要 Key）

```text
使用 danmaku 技能为 F:\video\demo.mp4 生成弹幕
```

```text
用 danmaku 给 D:\novel\第一卷.txt 加段评，要热闹一点
```

```text
用 danmaku 给 D:\novel\修仙界外卖员.epub 的第 12 章到第 15 章加段评
```

```text
用 danmaku 给 D:\comic\ch01 这个漫画文件夹生成弹幕，导出截图和报告
```

```text
用 danmaku 给 D:\comic\第3卷.pdf 的第 10 到 24 页生成弹幕
```

助手跑完会告诉你弹幕条数、输出目录，并给你看截图墙。所有文件都在输入文件旁边的 `<文件名>.danmaku/out/` 里。

更多说法：

- 「密度调到 dense / flood」：更热闹。数字也行，视频按每分钟条数算。
- 「先采集一下最新的二次元热梗再生成」
- 「导出一个 gif 动图」
- 「把弹幕压进视频，只要 1 分 20 秒到 1 分 50 秒」
- 「只要 B 站 XML」
- 「弹幕用英文写」「弹幕用日文写」

### 长篇只做几章

小说和漫画可以只做一部分，不用一次跑完整本：

```bash
danmaku chapters 小说.epub                         # 看目录和编号，--find 夜雨 可以按标题查找
danmaku prepare 小说.epub --chapters 第12章-第15章   # 也可以写编号：--chapters 3-5,8
danmaku prepare 漫画.pdf --pages 10-24
```

- 每个部分有自己的工作目录，今天做前五章、明天接着做，互不影响。
- 导出里的 `positions.json` 记着每一段、每一页在原作里的位置，方便把段评放回自己的网站或 App。
- 一键命令同样支持：`danmaku run 小说.epub --chapters 1-3 --provider qwen --api-key sk-xxx`。

### 导出成品视频

```bash
danmaku export "<工作目录>" --formats mp4                      # 压好弹幕的 MP4，整片
danmaku export "<工作目录>" --formats mp4 --clip 01:20-01:50   # 只要这一段
danmaku export "<工作目录>" --formats overlay                  # 只有弹幕、背景透明的 .mov，给剪辑软件用
```

- `mp4`：H.264，分辨率、帧率、时长和原视频一样，弹幕的位置和 ASS 文件一样。AAC、MP3 等常见格式的声音原样复制，其它转成 AAC。
- `overlay`：ProRes 4444，带透明通道，叠在原视频上面一层用。透明通道是解码出来核对的，没有在剪映、Premiere、达芬奇里实际导入过。
- 两种都要重新编码，慢、文件大，所以不在默认格式和 `all` 里，写出名字才导出。只用于视频。
- mp4 只带画面和一条音轨，内嵌字幕轨和章节不带过去；HDR 视频没有做色调映射，颜色可能有变化。
- 一键命令同样支持：`danmaku run demo.mp4 --provider qwen --api-key sk-xxx --formats +mp4 --clip 01:20-01:50`。

更多说明见 [output_format.md](danmaku/references/output_format.md)。

### 英文和日文弹幕

弹幕默认写中文，也可以写英文或日文：

```text
用 danmaku 给 F:\video\demo.mp4 生成英文弹幕
```

```bash
danmaku prepare demo.mp4 --lang en                                    # 日文是 --lang ja，默认 zh
danmaku run demo.mp4 --lang ja --provider qwen --api-key sk-xxx
```

| 英文 `--lang en` | 日文 `--lang ja` |
|---|---|
| ![英文弹幕](docs/images/lang-en.jpg) | ![日文弹幕](docs/images/lang-ja.jpg) |

截图取自 [Big Buck Bunny](https://peach.blender.org/)（© Blender Foundation，CC BY 3.0）里 2 分 10 秒的一段。内容弹幕是 AI 助手照着写作包写的，笑声、刷屏这类由规则生成。

- **不是把中文弹幕翻译过去**。网名、人设的说话方式、规则弹幕、颜文字和梗库，英文和日文各写了一套：英文像直播间和一起看片时的聊天，日文像 niconico。内置的梗英文 167 条、日文 193 条，比中文的少。
- **作品是什么语言都行**。写弹幕的人看得懂剧情，但不会去复读另一种语言的台词。
- **语言只选一次**。`prepare --lang` 把它记在工作目录里，后面的 `plan`、`assemble`、`export`、`check` 都跟着它，写作包、返工包和写法指南也换成这种语言。想换一种，用 `plan --lang ja` 重新规划，理解结果不用重写。
- **长度和质检各有一套**。英文按单词算长度，日文按字算。英文拦「a testament to」「in this scene」这类话，日文拦「〜が描かれている」这类书评腔。
- **热梗按语言分开存**，不会混用。`--hot-url` 给的热榜如果是中文的，做英文或日文弹幕时不用它。
- **截图、HTML 报告和 `check` 的结果用弹幕的语言**，命令行提示仍然是中文。

目前的限制：英文和日文弹幕里不带 emoji，因为截图和压制用的字体画不出来；两种语言的梗库、网名和写法指南还没有请母语者审过，觉得哪里不自然，欢迎提 Issue。

### 给已有弹幕的作品补弹幕

```text
用 danmaku 给 F:\video\demo.mp4 补弹幕，已有的弹幕在 F:\video\demo.xml，导出合并后的 XML
```

分步命令就是在 plan 时加 `--existing`，导出时选 `--emit`（技能目录下把 `danmaku` 换成 `python scripts/danmaku.py`）：

```bash
danmaku plan "<工作目录>" --density dense --existing demo.xml
danmaku export "<工作目录>" --emit merged        # 真实弹幕 + 新弹幕，放在 out/merged/
danmaku check "<工作目录>" --reference demo.xml  # 和真实弹幕逐项对照
```

- `--existing` 可以给多次。支持 B 站 XML（带 BOM 也行，高级弹幕 mode 7/8 跳过）、本工具的 JSONL、ArtPlayer / DPlayer 的 JSON，不支持 ASS。
- 目标密度照 `--density` 算，真实弹幕算已占用的部分，每段只补 `目标 − 已有`。超出时长或时间为负的真实弹幕会丢掉；开头 0 秒堆着的一大堆只算一点，不会吃掉片头的名额。
- `--emit new`（默认）只导出新弹幕；`--emit merged` 导出合并后的全部弹幕，真实弹幕在 XML 里的 `p` 属性原样保留，ASS 先给真实弹幕排轨道。
- `check` 不打总分，逐项列出密度和剧情强度的相关、长度分布、彩色/顶部/底部比例、重复率等；不给 `--reference` 时和计划比，`--set merged` 检查合并后的一份。
- `plan --style-from 真实弹幕.xml`：从一份真实弹幕里量出长度、彩色、顶部/底部、小字号的比例，按它来规划。

一键模式也能用：`danmaku run demo.mp4 --provider qwen --api-key sk-xxx --existing demo.xml --emit merged`。

### 一键命令行（需要大模型 Key）

```bash
pip install git+https://github.com/HoneyMeta/ai-danmaku-generator
danmaku run F:/video/demo.mp4 --provider qwen --api-key sk-xxx --density dense
```

### 在代码里调用

```python
from danmakugen import generate, LLMConfig

result = generate(
    "F:/video/demo.mp4",
    llm=LLMConfig(provider="qwen", api_key="sk-xxx"),   # 或 provider="claude"，读取 ANTHROPIC_API_KEY
    density="dense",
)
print(len(result.danmaku), result.files["html"])
for d in result.danmaku[:5]:
    print(d["t"], d["user"]["name"], d["text"])
```

要英文或日文弹幕，加上 `lang="en"` 或 `lang="ja"`。

<details>
<summary><b>展开查看：支持的模型服务与配置</b></summary>

| `provider` | 默认模型 | 视觉 | Key 环境变量 |
|---|---|---|---|
| `claude` | `claude-opus-5-6`（官方 anthropic SDK，`pip install anthropic`） | ✓ | `ANTHROPIC_API_KEY` 或 `ant auth login` |
| `qwen` | `qwen-plus` / 视觉 `qwen3.7-plus` | ✓ | `DASHSCOPE_API_KEY` |
| `doubao` | `doubao-seed-2-0-lite-260428` | ✓ | `ARK_API_KEY` |
| `glm` | `glm-4.7-flash` / 视觉 `glm-4.6v-flash`（都免费） | ✓ | `ZHIPUAI_API_KEY` |
| `gemini` | `gemini-3.5-flash-lite` | ✓ | `GEMINI_API_KEY` |
| `deepseek` | `deepseek-flash` | ✓ | `DEEPSEEK_API_KEY` |
| `kimi` / `openai` / `openrouter` / `siliconflow` / `ollama` | 用 `--model` 指定，看图另加 `--vision-model` | 视模型而定 | 各自的 Key |
| `custom` | 任意 OpenAI 兼容接口：`--base-url` + `--model`，看图另加 `--vision-model` | 视模型而定 | `DANMAKU_LLM_API_KEY` |

默认模型名按各家官方文档核对于 2026-12-23。模型下线很快，正式跑之前可以先测一下：

```bash
danmaku doctor --llm --provider deepseek --api-key sk-xxx
```

它发一次很短的文字请求和一次纯色小图请求，告诉你 Key 对不对、模型还在不在、是不是真的看得到图。模型名失效时，会列出这个 Key 能用的相近模型。

写弹幕不需要长时间思考，所以 `deepseek`、`qwen`、`doubao`、`glm` 默认关掉思考，省时间也省 token。想打开就在代码里传 `LLMConfig(extra_body={})`。

通用环境变量：`DANMAKU_LLM_PROVIDER`、`DANMAKU_LLM_API_KEY`、`DANMAKU_LLM_BASE_URL`、`DANMAKU_LLM_MODEL`、`DANMAKU_LLM_VISION_MODEL`。

使用 Claude 时默认开启服务端拒答回退（`fallbacks`）：请求被安全分类器拒绝时，会自动换到回退模型继续完成。`claude-opus-5-6` 要求组织开启 30 天数据保留；用零数据保留（ZDR）的组织请加 `--model claude-opus-5-5 --vision-model claude-opus-5-5`。

视频没有字幕时，可以加 `--subs 字幕.srt` 指定字幕，或者 `--asr` 用 faster-whisper 识别语音（需 `pip install faster-whisper`）。

</details>

---

## 工作流程

```mermaid
flowchart LR
    A[视频 / 小说 / 漫画] --> B[prepare<br/>抽帧·联系表·字幕<br/>分段·分页]
    B --> C[理解<br/>片段·情绪·爆点<br/>角色外号]
    C --> D[热梗采集<br/>按圈层·带有效期]
    D --> E[plan<br/>密度曲线·刷屏·预警<br/>人设·网名·意图·字数]
    E --> F[写弹幕<br/>每个网友一句话]
    F --> G[assemble<br/>质检·去重·返工]
    G --> H[export<br/>XML·ASS·JSON<br/>截图·HTML 报告·MP4]
```

**理解**和**写弹幕**两步，在助手模式下由 AI 助手完成，在代码模式下由你配置的大模型完成。用的是同一份说明，所以两种模式出来的效果一致。其余步骤都是确定性的代码。

<details>
<summary><b>展开查看：完整功能清单</b></summary>

| 模块 | 功能 |
|---|---|
| **输入** | 视频：mp4 / mkv / mov / webm / flv 等。小说：txt / md / epub，自动识别章节，兼容 GBK、UTF-16 编码（`--lang ja` 时还有 Shift-JIS、EUC-JP）；EPUB 跳过封面、版权页、目录、注释号和注音。漫画：图片文件夹（可按话分子文件夹）/ cbz / zip / pdf / 图片版 epub，按自然顺序排页。长篇可以只选几章或几页 |
| **字幕** | 外挂字幕（同名 .srt / .ass / .vtt，优先选弹幕那种语言的）、内嵌字幕轨、faster-whisper 语音识别 |
| **语言** | 弹幕可以写中文、英文、日文（`--lang zh / en / ja`），默认中文；作品本身的语言不限 |
| **理解** | 均匀抽帧，相邻相似帧自动去重；3×3 联系表标注帧号与时间；理解结果按包保存，可断点续做 |
| **规划** | 4 档密度预设或自定义数值；按爆点强度生成密度曲线；复读名台词、刷屏、片头打卡、片尾道别、高能预警、楼中回复；情绪跟着爆点走（感动不抢跑，悲伤之后不笑）；Zipf 长尾的活跃网友分布，单个网友发言有上限；大会员彩色弹幕、顶部弹幕、小字号弹幕 |
| **网友** | 18 种人设 × 13 种意图；11 个圈层加权；按作品调整人群（原创作品几乎没有原著党，没有感情线就少有 CP 粉）；网名由 12 类词库和近 30 种命名模式组合；等级与大会员分布 |
| **梗库** | 内置约 400 条中文常青梗（含释义、用法、适用情绪和圈层），另有英文 167 条、日文 193 条；新梗带热度和有效期；新梗占比上限可调；支持 `memes add / search / stats` |
| **补弹幕** | `plan --existing` 读入作品已有的真实弹幕（B 站 XML / JSONL / ArtPlayer、DPlayer JSON），按目标曲线逐段补差额；可以回复真实弹幕；`export --emit merged` 合并导出 |
| **质检** | 拦截书面腔、描述画面、复述剧情、AI 口癖、超长、没换掉的梗模板「XX」；附近重复弹幕去重（短句可以复读真实弹幕，长句和附近真实弹幕几乎一样才去掉）；没通过的自动生成返工包，或降级为规则弹幕 |
| **自查** | `check` 对照真实弹幕或计划，逐项比较密度、长度、颜色、位置、重复率；`plan --style-from` 按真实弹幕的长度和颜色、位置比例规划 |
| **导出** | JSONL、B 站 XML、ASS（按滚动轨道排布，互不遮挡，顶部弹幕和滚动弹幕互相避让，刷屏时放不下的自动省略，深色弹幕自动描白边）、ArtPlayer / DPlayer / 通用 JSON、截图（视频带播放器底栏，小说带段评面板）、截图墙、GIF、HTML 报告；另有压好弹幕的 MP4 和透明背景的弹幕视频（ProRes 4444），可以只导一段 |
| **调用** | Agent Skill（免 Key）、命令行 `danmaku run`、Python `generate()` 和分步 API；所有命令输出 JSON，方便助手和脚本衔接 |

</details>

---

## 项目结构

- `danmaku/SKILL.md`：技能入口，AI 助手按它的步骤工作。
- `danmaku/references/`：给助手和大模型的说明。`danmaku_style.md` 是弹幕写法，生成质量的关键就在这里。`en/` 和 `ja/` 是英文、日文弹幕用的。
- `danmaku/scripts/danmakugen/`：Python 包。
  - `ingest.py`：抽帧和切分。
  - `scenes.py`：合并理解结果。
  - `planner.py`：规划弹幕。
  - `assembler.py`：合并与质检。
  - `exporters/`：各种导出格式。
  - `lang/`：和语言有关的文字、长度和字体，一种语言一个文件。
  - `llm/`：模型接入。
  - `auto.py`：一键流水线。
- `danmaku/scripts/danmakugen/data/`：人设、规则模板、网名词库、常青梗库。英文、日文的在 `en/`、`ja/` 里。
- `examples/`：示例小说；`tests/`：自动化测试。

<details>
<summary><b>展开查看：环境变量</b></summary>

| 变量名 | 说明 |
|---|---|
| `DANMAKU_LLM_PROVIDER` / `API_KEY` / `BASE_URL` / `MODEL` / `VISION_MODEL` | 代码模式下的模型配置，也可以用各服务商自己的 Key 变量 |
| `DANMAKU_FONT` | 截图和成品视频用的字体文件路径，默认自动查找微软雅黑、苹方、思源黑体、文泉驿；日文弹幕先找游ゴシック、メイリオ、ヒラギノ、Noto Sans CJK |
| `DANMAKU_HOME` | 热梗缓存目录，默认 `~/.ai-danmaku-generator` |
| `IMAGEIO_FFMPEG_EXE` | 改用自己的 ffmpeg，写它的完整路径。自带的那个缺少压制弹幕要用的部件时才需要 |

</details>

<details>
<summary><b>最新版本 v0.6.0 更新摘要</b></summary>

- 弹幕可以写英文和日文：`--lang en`、`--lang ja`。网名、人设、规则弹幕、梗库和写法指南各写了一套，不是翻译。
- 语言记在工作目录里，后面的命令自动跟着。默认仍是中文，同一个种子的结果和 v0.5.0 一样。
- 修复 `plan --rules-only` 在名场面处留下没写的弹幕、导致 `assemble` 报错的问题。
- 上一版 v0.5.0：直接导出压好弹幕的 MP4，或透明背景、只有弹幕的视频。完整记录见 [CHANGELOG.md](CHANGELOG.md)。

</details>

---

## 免责声明

- 本项目生成的弹幕、网名、等级和用户 ID 均由程序虚构，不对应任何真实用户。如与真实账号雷同，纯属巧合。
- 梗库条目整理自公开的网络流行语，释义为本项目自行撰写。各个梗的出处和相关权利归原作者。
- 请确保你对输入的视频、小说、漫画拥有合法的使用权利。
- 生成内容在何处、以何种方式使用，由使用者自行决定，并自行遵守所用平台的规则和当地法律法规。本项目只提供技术工具，不对生成内容的使用方式和后果承担责任。
- 补弹幕合并导出时，生成的弹幕都带标记：JSONL 里真实弹幕的 `source` 是 `existing`，其余都是生成的；B 站 XML 里生成弹幕的用户 hash 一律以 `aidm` 开头，站点可以据此识别和移除。

## 路线图与贡献

- **路线图**：JavaScript / TypeScript 版本；直播弹幕模式（按时间流实时生成）；更多圈层的梗库；更多语言的弹幕（现在有中文、英文、日文）。
- **参与贡献**：欢迎提交 Issue 和 PR。特别欢迎这几类贡献：
  - 补充梗库，见 `danmaku/scripts/danmakugen/data/memes_evergreen.jsonl` 的字段格式。英文、日文的在同一目录的 `en/`、`ja/` 里，特别欢迎母语者来改。
  - 补充网名词库和人设。
  - 改进 `references/danmaku_style.md` 里的写法指南。

## 许可证

[MIT](LICENSE) © 2026 HoneyMeta and ai-danmaku-generator contributors

演示素材 Big Buck Bunny © 2008 Blender Foundation | [peach.blender.org](https://peach.blender.org/)，以 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) 许可使用。
