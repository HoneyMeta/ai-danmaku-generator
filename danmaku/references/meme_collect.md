# 采集当下热梗

库里自带一批常青梗（`data/memes_evergreen.jsonl`），这些放到哪年都能用。但弹幕好不好玩，很大程度看有没有**当下正在流行的梗**。所以生成之前，先去网上采一轮新梗。

## 什么时候采

- 第一次使用，或者距离上次采集超过两周：运行 `python scripts/danmaku.py memes stats <工作目录>`，看 `freshness.fresh`（新梗条数）和 `freshNewest`（最近一次采集的日期）。
- 作品属于某个特定圈子（游戏、体育、某部番）：按 `meta.json` 的 `circles` 去对应圈子补采。
- 用户点名「用最新的梗」。

## 去哪采、怎么采

按类别搜索，每类搜一两次就够，不需要穷举：

| 类别 | 搜索方向（把年月换成当前时间） |
|---|---|
| 通用 | 「<当前年月> 网络热梗」「最近流行的梗」「本月热梗盘点」 |
| 二次元 | 「本季新番 热梗」「B站 动画区 热门弹幕」 |
| 游戏 | 「最近火的游戏梗」「某游戏 梗」 |
| 影视 | 「热播剧 名场面 梗」「最近电影 出圈台词」 |
| 鬼畜 | 「B站 鬼畜区 新梗」 |
| 体育 | 「最近体育圈 梗」「赛事 名场面」 |
| 生活 | 「打工人 新梗」「年轻人 最近流行语」 |
| 音乐 | 「最近爆火的歌 梗」「洗脑神曲」 |

可以参考的来源：B站热门和每周必看、微博热搜、抖音热榜、小红书、知乎「最近有什么梗」、萌娘百科、小鸡词典。只要梗本身，不要搬运别人的原文。

## 写进库里

整理成 JSONL，一行一个梗，交给 `memes add`：

```bash
python scripts/danmaku.py memes add <工作目录> --file fresh.jsonl
```

新梗会同时写进工作目录（`memes.fresh.jsonl`）和全局缓存（`~/.ai-danmaku-generator/memes.fresh.jsonl`），以后的作品直接复用，到期自动失效。不写工作目录就只写缓存；加 `--no-cache` 就只写工作目录。

每条梗的字段：

```json
{"text": "梗本体（弹幕里会出现的样子）", "variants": ["常见变体"],
 "meaning": "一句话说清它什么意思（用自己的话写）", "use": "什么情境下用、怎么用",
 "intents": ["meme", "roast"], "moods": ["funny", "absurd"], "circles": ["通用"],
 "category": "通用", "heat": 4, "ttl_days": 60, "source": "来源平台", "example": "一条用了这个梗的弹幕示例"}
```

字段说明：

- `intents`：从 laugh / emotion / hype / question / quote / meta / reply / comment / roast / knowledge / meme / ship / prophecy 里选。
- `moods`：从 funny / touching / sad / sweet / hype / tense / scary / awkward / absurd / epic / daily / twist / gross / cute / angry 里选，表示适合什么情绪的画面。
- `heat`：1~5，表示现在有多火。越火被选中的概率越高。
- `ttl_days`：多少天后过期。季节性、事件性的梗设短一点（30~60），能沉淀成常用语的设长一点（120~180）。
- `when`（可选）：`opening` 或 `ending`。只在开头（「前排」）或结尾（「完结撒花」）才说得通的梗填它，其它时候不会被推荐。

采集质量比数量重要。一次 20~40 条、各类别都有，就很好用了。生成时，新梗占全部弹幕的比例由 `--fresh-ratio` 控制，默认 12%，不会让整屏都是新梗。
