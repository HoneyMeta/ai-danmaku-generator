# Collecting current memes

The tool ships with evergreen memes (`data/en/memes_evergreen.jsonl`) that work in any year. A chat feels current when some of its memes are current, so collect a fresh round before generating.

Only memes that people use **in English**. Do not translate Chinese or Japanese ones. The program keeps the languages apart: English memes go to `memes.fresh.en.jsonl` and are only used for English comments.

## When

- First use, or the last round is more than two weeks old: run `python scripts/danmaku.py memes stats <work dir>` and look at `freshness.fresh` (how many) and `freshNewest` (the last date).
- The work belongs to a certain community (a game, a sport, a series): look at `circles` in `meta.json` and collect for that one.
- The user asks for the newest memes.

## Where and how

One or two searches per category are enough:

| Category | Search for (put in the current month and year) |
|---|---|
| general | "memes <month year>", "new slang <month year>", "tiktok trends explained <month year>" |
| anime | "anime memes this season", "most discussed anime episode <month year>" |
| games | "gaming memes <month year>", "twitch chat memes", "new twitch emotes meaning" |
| film | "movie memes <month year>", "quotes everyone is using from <current show>" |
| sports | "sports memes this week", "football memes <month year>" |
| life | "gen z slang <year>", "work memes <month year>" |
| music | "tiktok sound trend <month year>", "viral song meme" |

Useful sources: Know Your Meme, r/OutOfTheLoop, r/PeterExplainsTheJoke, the trending pages of YouTube and TikTok, Urban Dictionary (check twice). Take the meme, not somebody's post.

Leave out slurs, sexual jokes, politics, memes about real tragedies, and anything whose meaning you could not confirm.

## Adding them

One JSON object per line, then `memes add`:

```bash
python scripts/danmaku.py memes add <work dir> --file fresh.jsonl
```

They go into the work folder and into the shared cache (`~/.ai-danmaku-generator/memes.fresh.en.jsonl`), so the next work reuses them until they expire. Without a work folder, add `--lang en`; with `--no-cache` they stay in the work folder.

```json
{"text": "the meme as it appears in chat", "variants": ["common variants"],
 "meaning": "what it means, in one sentence of your own", "use": "when and how people use it",
 "intents": ["meme", "roast"], "moods": ["funny", "absurd"], "circles": ["general"],
 "category": "general", "heat": 4, "ttl_days": 60, "source": "where you found it", "example": "a comment that uses it"}
```

- `intents`: from laugh / emotion / hype / question / quote / meta / reply / comment / roast / knowledge / meme / ship / prophecy.
- `moods`: from funny / touching / sad / sweet / hype / tense / scary / awkward / absurd / epic / daily / twist / gross / cute / angry: which moments it suits.
- `circles`: from general / anime / games / film / remix / sports / tech / life / music / novels / food.
- `heat`: 1 to 5, how hot it is right now. Hotter ones are picked more often.
- `ttl_days`: when it expires. 30 to 60 for events and trends, 120 to 180 for what is turning into normal slang.
- `when` (optional): `opening` or `ending`, for memes that only make sense there.
- A gap in the meme is written `XX`.

Quality beats quantity: 20 to 40 across the categories is plenty. `--fresh-ratio` controls how many comments use a fresh meme, 12% by default.
