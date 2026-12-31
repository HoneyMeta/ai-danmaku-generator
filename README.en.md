<div align="center">

<img src="docs/images/banner.gif" alt="AI Danmaku Generator: believable bullet comments for videos, novels and comics" width="100%" />

<h1>AI Danmaku Generator · AI 弹幕生成器</h1>

<h3>One sentence, and your video, novel or comic gets a screen full of believable danmaku</h3>

<p>
  <a href="#preview">Preview</a> ·
  <a href="#install">Install</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#use-it-from-code">Library</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#disclaimer">Disclaimer</a>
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
  <a href="README.md"><img src="https://img.shields.io/badge/简体中文-d9d9d9?style=flat-square" alt="简体中文" /></a>
  <a href="README.en.md"><img src="https://img.shields.io/badge/English-155EEF?style=flat-square" alt="English" /></a>
</p>

</div>

**AI Danmaku Generator (AI 弹幕生成器)** is an open-source tool that uses LLMs to generate danmaku (弹幕, bullet comments): the scrolling comments that fly across videos on Bilibili and similar sites. It also writes paragraph comments (段评) for novels and on-page comments for comics.

Give it a video, a novel or a comic. It works out the plot and finds the big moments. Then it simulates a crowd of very different viewers, each with a believable nickname and today's memes:

- the passer-by who laughs at everything
- the sharp-tongued roaster
- the shipper who ships everyone
- the "class rep" who explains the plot
- the echo who repeats every famous line

The crowd floods the screen at the big moments, goes quiet in the slow parts, and posts "前方高能" (*incoming!*) just before things blow up.

There are two ways to use it:

- **As an Agent Skill.** One sentence in Claude Code, Codex or OpenCode, no API key needed.
- **As a Python library.** Bring a key for any LLM and you are three lines away from using it in your product.

Danmaku are written in Chinese by default, or in [English or Japanese](#english-and-japanese-danmaku) with `--lang en` / `--lang ja`.

Outputs:

- JSONL
- Bilibili XML
- ASS subtitles
- JSON for web players
- screenshots with the comments drawn in
- an HTML report
- on request, an MP4 with the comments burned in

<p align="center">
  <img src="docs/images/video-wall.jpg" alt="Big Buck Bunny with generated danmaku" width="100%" />
</p>

---

## A lively comment screen for every work

Good danmaku can make a dull film fun, and a chapter's comment section can be more entertaining than the chapter itself. Small video sites, novel apps and comic platforms often have the content but not the crowd. A new reader's first impression is an empty screen.

**One sentence to your AI assistant: videos, novels and comics**

Say "generate danmaku for F:\video\demo.mp4" in Claude Code or Codex. The assistant then:

1. installs the dependencies
2. samples frames and reads the subtitles
3. writes the comments
4. builds the report

Novels get paragraph comments and comics get per-page comments. Long works are split into small packs, and an interrupted run picks up where it stopped.

**Believable: viewers have personas, nicknames feel real, memes are current**

- **Personas.** 18 viewer personas, each with its own voice and typical comment length.
- **Nicknames.** Built from word pools and real naming habits, such as 「芝士焗番薯」, 「bili_47706270938」, 「凉宫春日厨」.
- **Memes.**
  - The built-in library has close to 400 evergreen memes in Chinese, 167 in English and 193 in Japanese.
  - Before each run, the tool collects the latest memes per community: anime, games, film, sports and others.
  - Fresh memes expire on their own.

**Pacing is decided by code**

The planner follows the story's intensity curve to decide three things: when the screen floods, who speaks, and what kind of comment they post. So:

- density spikes right after a big moment
- famous lines get echoed by dozens of viewers
- rewatchers warn "incoming!" before the twist
- someone shouts "前排" (*front row!*) at the start, and "完结撒花" (*the end, throw confetti*) at the end
- moods follow the story: tears arrive with the touching moment, not before it, and nobody laughs right after a sad one

The LLM (or your AI assistant) only writes each viewer's single line.

**Already has some comments? Fill only the gap**

Give it the danmaku a video already has (Bilibili XML, ArtPlayer or DPlayer JSON, or this tool's JSONL). Real comments count toward the density, and new ones fill the gap to the story curve section by section: a big moment real viewers left quiet gets its flood, a stretch they already filled gets nothing, and if there are already enough comments it plans none and tells you so. Some new comments reply to real ones, and long lines never copy a real comment next to them. Export only the new comments, or merge them with the real ones, which are kept exactly as they were.

**Ready to use**

- **XML** drops straight into players such as DanDanPlay and PotPlayer.
- **ASS** works in any player.
- **Finished videos:** an MP4 with the comments burned in, ready to post, or a transparent video of the comments alone to lay over the original in an editor.
- **ArtPlayer and DPlayer** JSON plugs into web players.
- **Screenshots and report:** the second or two after each big moment, with the screen at its fullest, become screenshots, and the HTML report has a live preview, a density chart and a segment-by-segment table.

## What makes it different?

### 1. The LLM does not improvise the whole thing

Ask an LLM to "write 100 danmaku for this video" and you get a neat retelling of the plot, spread evenly over the timeline, which is obviously fake. Research such as LOLGORITHM finds the same: direct prompting mostly produces "stylized summaries". We split the work into stages:

1. **Understand.** Frames are combined into contact sheets and sent with the subtitles. The model records each segment's plot, mood and big moments.
2. **Plan.** Code decides the density curve, the floods, the echoes and the warnings.
3. **Write.** Only then does the model write each comment, one by one: this viewer, this second, this intent, about this long.

### 2. Comments are written by "viewers", not by an AI

Each comment to write comes with a concrete persona, intent, length and context. Some also come with a suggested meme (skipped when it doesn't fit the moment) or a comment to reply to.

A quality pass then rejects the "AI voice": bookish wording, describing the picture, retelling the plot, going over length. Rejected lines are sent back for a rewrite.

Low-information comments are generated by rules: laughter, echoes, "front row" check-ins. That saves tokens and looks more real.

### 3. Three layers of memes, and fresh ones expire

- **Evergreen** memes that work in any year, shipped in the library.
- **Current** memes, collected per community before each run, with heat and an expiry date.
- **In-work** memes: character nicknames and echoed lines, taken from the understanding step.

Fresh memes are capped (12% by default). A screen full of brand-new memes reads like an ad campaign.

### 4. No key needed, or one line of code

In an AI assistant, the assistant does the viewing, understanding and writing itself, so no API key is needed. For batch jobs or your own product, use the Python library or the CLI. Supported backends:

- Claude, through the official SDK
- any OpenAI-compatible API, including DeepSeek, Qwen, Doubao, GLM, Gemini, Kimi, OpenRouter, SiliconFlow and Ollama

---

## Preview

The screenshots below come from two sources:

- the open movie [Big Buck Bunny](https://peach.blender.org/) (© Blender Foundation, CC BY 3.0)
- the sample novel bundled with the project

| | |
|---|---|
| ![Video: the big moment](docs/images/shot-1.jpg) | ![Video: revenge begins](docs/images/shot-2.jpg) |
| **Floods at big moments**: density spikes right after a beat | **Different personas**: roasts, memes, trivia and echoes on one screen |
| ![Novel paragraph comments](docs/images/novel.jpg) | ![HTML report](docs/images/report.png) |
| **Novel paragraph comments**, with likes, top comments first | **HTML report**: live preview, density chart, per-segment table |

---

## Install

In Claude Code, Codex, OpenCode or a similar assistant, send:

```text
Install https://github.com/HoneyMeta/ai-danmaku-generator
```

Or use the skills CLI:

```bash
npx skills add HoneyMeta/ai-danmaku-generator
```

Or copy the `danmaku/` folder into your assistant's skills directory:

| Assistant | Skills directory |
|---|---|
| Claude Code | `~/.claude/skills/` |
| Codex | `~/.agents/skills/` |
| OpenCode | `~/.config/opencode/skills/` |

The only dependencies are Pillow and imageio-ffmpeg, which bundles ffmpeg. The assistant checks and installs them on the first run. Comics in PDF also need `pip install pypdfium2`.

## Quick start

### In your AI assistant (no key)

```text
Use the danmaku skill to generate danmaku for F:\video\demo.mp4
```

```text
Use danmaku to add paragraph comments to D:\novel\vol1.txt, make it lively
```

```text
Use danmaku to add paragraph comments to chapters 12 to 15 of D:\novel\story.epub
```

```text
Use danmaku to generate danmaku for pages 10 to 24 of D:\comic\vol3.pdf
```

When it finishes, the assistant tells you the comment count and the output folder, and shows you the screenshot wall. Everything ends up in `<name>.danmaku/out/`, next to the input.

### Only a part of a long novel or comic

There is no need to run a whole book at once:

```bash
danmaku chapters story.epub                 # contents with numbers; --find rain searches the titles
danmaku prepare story.epub --chapters 3-5,8   # or titles: --chapters "Chapter 12-Chapter 15"
danmaku prepare comic.pdf --pages 10-24
```

- Input: novels in `.txt`, `.md` and `.epub`; comics as a picture folder (chapter folders inside are fine), `.cbz`, `.zip`, `.pdf` (`pip install pypdfium2`) or picture `.epub`.
- Every part has a work folder of its own, so you can do five chapters today and the next five tomorrow.
- `positions.json` in the output says where each paragraph and page is in the original, so that an app can put the comments back.
- `danmaku run` takes the same options.

### Export a finished video

```bash
danmaku export "<work dir>" --formats mp4                      # the whole video with the danmaku burned in
danmaku export "<work dir>" --formats mp4 --clip 01:20-01:50   # only this part
danmaku export "<work dir>" --formats overlay                  # danmaku alone on a transparent background, a .mov for editors
```

- `mp4` is H.264 with the resolution, frame rate and length of the original, and the comments sit where the ASS file puts them. Sound in AAC, MP3 and other common formats is copied; the rest becomes AAC.
- `overlay` is ProRes 4444 with a straight alpha channel; put it on the track above the original. The alpha channel was checked by decoding it. Importing it into CapCut, Premiere or DaVinci Resolve has not been tested.
- Both re-encode, so they are slow and the files are big. They are not part of the defaults or of `all`: name them to get them. They only apply to videos.
- An MP4 gets the picture and one audio track; embedded subtitle tracks and chapters are left out. HDR video is not tone-mapped, so its colours may change.
- The one-shot mode takes the same options: `danmaku run demo.mp4 --provider qwen --api-key sk-xxx --formats +mp4 --clip 01:20-01:50`.

### English and Japanese danmaku

Danmaku are Chinese by default. They can also be written in English or Japanese:

```text
Use danmaku to generate English danmaku for F:\video\demo.mp4
```

```bash
danmaku prepare demo.mp4 --lang en                                    # Japanese: --lang ja, default: zh
danmaku run demo.mp4 --lang ja --provider qwen --api-key sk-xxx
```

| English, `--lang en` | Japanese, `--lang ja` |
|---|---|
| ![English danmaku](docs/images/lang-en.jpg) | ![Japanese danmaku](docs/images/lang-ja.jpg) |

The pictures show a stretch of 2 min 10 s of [Big Buck Bunny](https://peach.blender.org/) (© Blender Foundation, CC BY 3.0). An AI assistant wrote the lines from the fill packs; laughter, echoes and the like come from rules.

- **They are not translated Chinese danmaku.** Nicknames, the voices of the personas, rule texts, kaomoji and memes were written separately for each language. English reads like live chat and watch parties, Japanese like niconico. The built-in library has 167 English and 193 Japanese memes, fewer than the Chinese one.
- **The work can be in any language.** The writer understands the plot, but lines in another language are not echoed.
- **You choose once.** `prepare --lang` stores the language in the work folder, and `plan`, `assemble`, `export` and `check` follow it. Fill packs, fix packs and the writing guide are in that language too. To change it, plan again with `plan --lang ja`; the notes about the story stay as they are.
- **Lengths and quality checks are set per language.** English lengths are words, Japanese lengths are characters. English lines such as "a testament to" and "in this scene" are rejected, and so is the Japanese review tone (〜が描かれている).
- **Fresh memes are stored per language** and never mixed. If the hot list given with `--hot-url` is Chinese, it is not used for English or Japanese.
- **Screenshots, the HTML report and the output of `check`** use the language of the danmaku. Command-line messages are still Chinese.

Limits: English and Japanese danmaku have no emoji, because the fonts used for screenshots and burned-in video cannot draw them. The memes, nicknames and writing guides of both languages have not been reviewed by native speakers yet; if something sounds off, please open an issue.

### Fill the gaps in existing danmaku

```text
Use danmaku to fill in danmaku for F:\video\demo.mp4; the existing comments are in F:\video\demo.xml; export the merged XML
```

Step by step, add `--existing` to `plan` and choose `--emit` on export (inside the skill folder, `danmaku` is `python scripts/danmaku.py`):

```bash
danmaku plan "<work dir>" --density dense --existing demo.xml
danmaku export "<work dir>" --emit merged        # real + new comments, in out/merged/
danmaku check "<work dir>" --reference demo.xml  # compare with the real comments, metric by metric
```

- `--existing` can be given more than once. It reads Bilibili XML (a BOM is fine; advanced mode 7/8 comments are skipped), this tool's JSONL, and ArtPlayer / DPlayer JSON. ASS is not accepted.
- The target still comes from `--density`. Real comments count as already occupied, and each section only gets `target − existing`. Real comments with a negative time or past the end are dropped; a heap of comments at 0 s counts as very little, so it can't eat the opening.
- `--emit new` (default) exports only the new comments. `--emit merged` exports everything: real comments keep their XML `p` attribute verbatim, and the ASS layout gives them lanes first.
- `check` gives no overall score. It lists each metric side by side: density vs story intensity, length distribution, colour / top / bottom shares, repeat rate. Without `--reference` it compares with the plan; `--set merged` checks the merged set.
- `plan --style-from real.xml` measures lengths and colour, top / bottom and small-font shares from real danmaku and plans with them.

The one-shot mode takes the same options: `danmaku run demo.mp4 --provider qwen --api-key sk-xxx --existing demo.xml --emit merged`.

### One-shot CLI (needs an LLM key)

```bash
pip install git+https://github.com/HoneyMeta/ai-danmaku-generator
danmaku run F:/video/demo.mp4 --provider qwen --api-key sk-xxx --density dense
```

### Use it from code

```python
from danmakugen import generate, LLMConfig

result = generate(
    "F:/video/demo.mp4",
    llm=LLMConfig(provider="qwen", api_key="sk-xxx"),   # or provider="claude" (reads ANTHROPIC_API_KEY)
    density="dense",
)
print(len(result.danmaku), result.files["html"])
```

For English or Japanese danmaku, add `lang="en"` or `lang="ja"`.

<details>
<summary><b>Supported providers</b></summary>

| `provider` | Default model | Vision | Key variable |
|---|---|---|---|
| `claude` | `claude-opus-5-6` (official `anthropic` SDK) | ✓ | `ANTHROPIC_API_KEY` or `ant auth login` |
| `qwen` | `qwen-plus` / `qwen3.7-plus` | ✓ | `DASHSCOPE_API_KEY` |
| `doubao` | `doubao-seed-2-0-lite-260428` | ✓ | `ARK_API_KEY` |
| `glm` | `glm-4.7-flash` / `glm-4.6v-flash` (both free) | ✓ | `ZHIPUAI_API_KEY` |
| `gemini` | `gemini-3.5-flash-lite` | ✓ | `GEMINI_API_KEY` |
| `deepseek` | `deepseek-flash` | ✓ | `DEEPSEEK_API_KEY` |
| `kimi` / `openai` / `openrouter` / `siliconflow` / `ollama` | set `--model`, plus `--vision-model` for images | depends | their own keys |
| `custom` | any OpenAI-compatible API: `--base-url` + `--model`, plus `--vision-model` for images | depends | `DANMAKU_LLM_API_KEY` |

Default model ids were checked against each provider's own documentation on 2026-12-23. Models are retired quickly, so test before a long run:

```bash
danmaku doctor --llm --provider deepseek --api-key sk-xxx
```

It sends one short text request and one small plain-colour image, and tells you whether the key works, whether the model still exists and whether it really sees the image. If a model id is gone, the error lists similar models your key can use.

One-line comments need no long reasoning, so thinking is switched off by default for `deepseek`, `qwen`, `doubao` and `glm`, which saves time and tokens. To leave it on, pass `LLMConfig(extra_body={})` in code.

With Claude, server-side refusal fallbacks are on by default: a declined request is continued on a fallback model. `claude-opus-5-6` requires 30-day data retention; organizations with zero data retention should add `--model claude-opus-5-5 --vision-model claude-opus-5-5`.

</details>

---

## How it works

```mermaid
flowchart LR
    A[video / novel / comic] --> B[prepare<br/>frames · contact sheets<br/>subtitles · paragraphs · pages]
    B --> C[understand<br/>segments · moods · beats<br/>nicknames]
    C --> D[memes<br/>per community · with TTL]
    D --> E[plan<br/>density curve · floods · warnings<br/>persona · nickname · intent · length]
    E --> F[write<br/>one line per viewer]
    F --> G[assemble<br/>QC · dedupe · rewrite]
    G --> H[export<br/>XML · ASS · JSON<br/>screenshots · HTML report · MP4]
```

Two steps are done by a model: **understand** and **write**. In agent mode your AI assistant does them; in library mode the LLM you configure does. Both read the same instructions, so the results match. Every other step is deterministic code.

<details>
<summary><b>Latest version: v0.6.0</b></summary>

- Danmaku in English and Japanese: `--lang en`, `--lang ja`. Nicknames, personas, rule texts, memes and the writing guide were written for each language, not translated.
- The work folder remembers the language and the later commands follow it. Chinese is still the default, and the same seed gives the same result as v0.5.0.
- Fixed: `plan --rules-only` left lines to write at the big moments, and `assemble` then stopped with an error.
- Before that, v0.5.0 added the MP4 with burned-in danmaku and the transparent video of the danmaku alone. Full history: [CHANGELOG.md](CHANGELOG.md) (Chinese).

</details>

---

## Disclaimer

- **Everything about the viewers is invented.** All comments, nicknames, levels and user IDs are made up by the program and do not belong to real users. Any resemblance to real accounts is coincidental.
- **About the meme library.** Entries are collected from public internet slang. The explanations were written by this project. Each meme belongs to its original creators.
- **Your input material.** Make sure you have the rights to the videos, novels and comics you feed in.
- **How you use the output is your decision.** You are responsible for following the rules of the platforms you use and your local laws. This project is a tool and is not responsible for how its output is used.
- **Generated comments are marked in merged output.** In JSONL, real comments have `source: "existing"` and every other line is generated; in Bilibili XML, every generated comment's user hash starts with `aidm`, so site owners can find and remove them.

## Roadmap and contributing

- **Roadmap**:
  - a JavaScript / TypeScript version
  - a live-stream mode
  - more community meme packs
  - danmaku in more languages (now Chinese, English and Japanese)
- **Contributing**: issues and PRs are welcome. We especially welcome:
  - meme entries (see the fields in `danmaku/scripts/danmakugen/data/memes_evergreen.jsonl`; English and Japanese are in `en/` and `ja/` next to it, and native speakers are especially welcome)
  - nickname word pools and personas
  - improvements to the writing guide `danmaku/references/danmaku_style.md`

## License

[MIT](LICENSE) © 2026 HoneyMeta and ai-danmaku-generator contributors

Demo footage: Big Buck Bunny © 2008 Blender Foundation | [peach.blender.org](https://peach.blender.org/), used under [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/).
