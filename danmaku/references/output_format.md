# 输出格式

导出目录默认是 `<工作目录>/out/`。

| 文件 | 说明 |
|---|---|
| `danmaku.jsonl` | 主输出，一行一条，字段最全 |
| `<标题>.xml` | B 站格式弹幕，弹弹play、NipaPlay、PotPlayer 插件、DanmakuFactory、Danmaku Anywhere 等都能直接加载 |
| `<标题>.danmaku.ass` | ASS 字幕，滚动弹幕已排好轨道，任何播放器挂上就能看 |
| `<标题>.with-danmaku.mp4` | 压好弹幕的成品视频（`--formats +mp4`），见下文 |
| `<标题>.overlay.mov` | 透明背景、只有弹幕的视频，给剪辑软件用（`--formats +overlay`），见下文 |
| `artplayer.json` | ArtPlayer `artplayer-plugin-danmuku` 的 `danmuku` 数据 |
| `dplayer.json` | DPlayer 弹幕接口 v3 的返回格式 |
| `danmaku.json` | 简单数组，自己写前端时用 |
| `positions.json` | 小说、漫画：编号和原作的对应关系，见下文。作品没有分章、又是整部做的时候没有这个文件 |
| `shots/shot-XX.jpg` | 带弹幕的截图（视频带播放器底栏，小说是带段评面板的阅读页） |
| `wall.jpg` | 截图墙 |
| `preview.gif` | 弹幕最密的几秒做成的动图（`--formats gif`） |
| `report.html` | 报告：在线预览、截图、密度曲线、逐段明细、人设和意图分布 |

## 弹幕的语言

`prepare --lang en`（或 `ja`）选弹幕的语言，记在两个地方：

- `manifest.json` 的 `lang`：这个工作目录要做什么语言。`plan` 和 `memes` 看它。`plan --lang` 会改它。
- `plan.json` 的 `lang`：这份规划是什么语言。`assemble`、`export`、`check` 和返工包看它，所以换了语言要重新 `plan`。

没有 `lang` 就是中文，以前的工作目录不用动。导出文件的格式和字段名对三种语言都一样，`persona`、`intent` 这些值也一样。不同的只有：

- 截图里的文字、截图墙的标题、HTML 报告、`check` 的输出用弹幕的语言。
- 英文弹幕的长度（`plan.json` 里的 `len`、`check` 里的长度）是单词数，中文和日文是字数。
- ASS 里写的字体：中文是微软雅黑，英文是 Arial，日文是 Yu Gothic。播放器所在的电脑没有这个字体时，会换成别的字体。
- 新梗分开存：中文 `memes.fresh.jsonl`，英文 `memes.fresh.en.jsonl`，日文 `memes.fresh.ja.jsonl`，工作目录和 `~/.ai-danmaku-generator/` 里都是这样。
- 英文和日文弹幕里的 emoji 会被去掉，截图和压制用的字体画不出来。

## danmaku.jsonl 字段

```json
{"id": "d00042", "t": 83.512, "text": "他怎么敢的", "mode": 1, "size": 25, "color": 16777215,
 "user": {"name": "芝士焗番薯", "uid": 384729113, "mid_hash": "9f3a1c2e", "level": 4, "vip": false},
 "persona": "roaster", "intent": "roast", "source": "llm", "seg": "g007",
 "meme": "（可选）用到的梗", "reply_to": "（可选）被回复的弹幕 id", "likes": 12}
```

| 字段 | 含义 |
|---|---|
| `t` | 位置。视频是秒；小说是段落编号（整数，第几段）；漫画是 `页码 + 页内进度`，比如 3.42 表示第 3 页、阅读进度 42% |
| `mode` | 1 滚动，4 底部，5 顶部（和 B 站一致） |
| `size` | 字号，25 普通，18 小字 |
| `color` | 十进制 RGB |
| `user` | 虚构的网友：网名、uid、B 站风格的 8 位 hash、等级、是否大会员 |
| `persona` / `intent` | 人设和意图，取值见 `references/danmaku_style.md` |
| `source` | `llm` 由模型/助手写；`rule` 由规则生成（笑声、打卡、复读等）；`rule-fallback` 模型写的没过质检，换成了规则；`existing` 是补弹幕时作品原有的真实弹幕（只出现在 `--emit merged` 的输出里）。不是 `existing` 的都是生成的 |
| `seg` | 所属片段，对应 `scenes.json` |
| `likes` | 只有小说有，是段评的点赞数 |
| `reply_to` | 被回复的弹幕编号。`d` 开头是生成的弹幕，`e` 开头是真实弹幕（见工作目录的 `existing.jsonl`） |

生成网友的 `user.mid_hash` 一律以 `aidm` 开头（B 站 XML 里 `p` 属性的第 7 项也是它）。真实的 B 站用户 hash 是十六进制，不会这样开头，站点可以据此找出并移除生成的弹幕。

## 小说和漫画：对应回原作

只做了几章时，`t` 里的段落号和页码从 1 重新数。要把段评放回自己的网站或 App，用 `positions.json`：

```json
{"unit": "para", "chapters": [{"no": 12, "title": "第十二章 夜雨", "start": 1, "end": 46, "source_start": 803}]}
```

- `no`：这一章在整部作品目录里的编号；`start` / `end`：它占的段落（漫画是页）。
- 这一章里的第几段 = `t - start + 1`；整部作品里的第几段 = `t - start + source_start`。
- 太长的段落会切成几段（每段最多约 400 字，`--lang en` 时约 1000 个字母），所以段数可能比原文多。
- 漫画另有 `pages`：`page` 是这里的页码，`source_page` 是原作的页码，`source` 是图片文件名。

## 补弹幕：合并导出

`plan --existing` 读入的真实弹幕整理后存在工作目录的 `existing.jsonl`，按时间编号 `e00001`、`e00002`……

`export --emit merged` 把真实弹幕和新弹幕合在一起导出，默认目录 `out/merged/`：

- `danmaku.jsonl`：真实弹幕的 `source` 是 `existing`，来自 B 站 XML 的还带着原来的 `p`。
- B 站 XML：真实弹幕的 `p` 属性原样写回，`chatid` 沿用原文件。
- ASS、截图、GIF：先给真实弹幕排轨道，新弹幕只占剩下的位置。

`--emit new`（默认）只有新弹幕，没有任何真实弹幕。

## 成品视频：mp4 和 overlay

```bash
python scripts/danmaku.py export "<工作目录>" --formats mp4                       # 只导出成品视频，不重做别的
python scripts/danmaku.py export "<工作目录>" --formats mp4 --clip 01:20-01:50    # 只要这一段
python scripts/danmaku.py export "<工作目录>" --formats overlay                   # 只有弹幕，背景透明
```

两种都只用于视频，都要整段重新编码，慢、文件大，所以不在默认格式和 `all` 里。画的就是 ASS 文件里的弹幕：同样的排版，放不下的同样不显示。

| | `mp4` | `overlay` |
|---|---|---|
| 编码 | H.264（CRF 18，yuv420p，faststart） | ProRes 4444，带透明通道（直通 alpha，不是预乘） |
| 画面 | 分辨率、帧率、时长和原视频一样；竖拍的视频会转正；宽高是奇数时裁掉一个像素 | 和原视频显示出来的尺寸一样，像素是正方形 |
| 帧率 | 可变帧率的视频保持可变，不补帧也不丢帧 | 固定帧率；原视频是可变帧率时，取它的基准帧率 |
| 声音 | AAC、MP3、AC-3、E-AC-3、ALAC 原样复制，其它转 AAC；用了 `--clip` 时一律转 AAC，切点才准 | 没有声音 |

- `--clip 开始-结束`：文件名会带上时间，如 `标题.with-danmaku.01m20s-01m50s.mp4`。`01:20-` 表示一直到结尾。
- 只带一条音轨（默认的那条），内嵌字幕轨和章节不带过去。
- HDR 视频压成 8 位 H.264，没有做色调映射，颜色可能和原视频不一样，导出时会有提示。
- 弹幕跟着原视频的帧走，10 帧、15 帧的视频里弹幕滚动会显得不够顺。
- 文件大小：1080p、30 帧的 `overlay` 实测，`dense` 密度一分钟约 200 MB，`flood` 约 320 MB。`mp4` 按画质编码，可能比原视频大。
- 编码时文件名是 `….part`，完成后才改成正式名字。失败时 `warnings` 里写着原因，其它文件照常导出。
- 字体：用 `--font` 或环境变量 `DANMAKU_FONT` 指定的字体文件，没有指定就用截图同款的系统字体。ASS 文件里写的字体不受它影响：中文弹幕是微软雅黑，英文是 Arial，日文是 Yu Gothic。
- 字的大小跟 ASS 文件一致，比截图里的小一些。在 Python 里可以用 `export(work, "mp4", ass_scale=1.3)` 调大。
- `overlay` 在剪辑软件里放在原视频上面一层、从 0 秒开始对齐。透明通道是解码出来核对的，没有在剪映、Premiere、达芬奇里实际导入过。
- 不能用时，`doctor` 的输出里 `mp4` 或 `overlay` 是 false，旁边写着缺什么。

想自己用 ffmpeg 压，就在放 ASS 文件的文件夹里运行 `ffmpeg -i 原视频 -vf "ass=标题.danmaku.ass" -c:a copy 输出.mp4`。
