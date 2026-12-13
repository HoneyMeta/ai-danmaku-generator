# 输出格式

导出目录默认是 `<工作目录>/out/`。

| 文件 | 说明 |
|---|---|
| `danmaku.jsonl` | 主输出，一行一条，字段最全 |
| `<标题>.xml` | B 站格式弹幕，弹弹play、NipaPlay、PotPlayer 插件、DanmakuFactory、Danmaku Anywhere 等都能直接加载 |
| `<标题>.danmaku.ass` | ASS 字幕，滚动弹幕已排好轨道，任何播放器挂上就能看，也能用 ffmpeg 压进视频 |
| `artplayer.json` | ArtPlayer `artplayer-plugin-danmuku` 的 `danmuku` 数据 |
| `dplayer.json` | DPlayer 弹幕接口 v3 的返回格式 |
| `danmaku.json` | 简单数组，自己写前端时用 |
| `shots/shot-XX.jpg` | 带弹幕的截图（视频带播放器底栏，小说是带段评面板的阅读页） |
| `wall.jpg` | 截图墙 |
| `preview.gif` | 弹幕最密的几秒做成的动图（`--formats gif`） |
| `report.html` | 报告：在线预览、截图、密度曲线、逐段明细、人设和意图分布 |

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
| `source` | `llm` 由模型/助手写；`rule` 由规则生成（笑声、打卡、复读等）；`rule-fallback` 模型写的没过质检，换成了规则 |
| `seg` | 所属片段，对应 `scenes.json` |
| `likes` | 只有小说有，是段评的点赞数 |

## 压进视频

```bash
ffmpeg -i input.mp4 -vf "ass=out/标题.danmaku.ass" -c:a copy output.mp4
```

Windows 路径里的盘符冒号要转义，比如 `ass='F\:/video/out/标题.danmaku.ass'`。
