# Understanding the work

`prepare` splits a work into **understanding packs** (`understand/pack-XX.md`):

- Video: 4 contact sheets per pack (3×3 frames, each labelled `#frame  time`) and the subtitles of that stretch.
- Novel: about 14,000 characters of text per pack, paragraphs numbered `[P12]`.
- Comic: a few original pages per pack.

Write one `scenes/part-XX.json` for every pack, and after the last one `scenes/meta.json`. The exact format is at the end of each pack.

The notes may be in any language. English is best here: the report shows them, and whoever writes the comments copies names and lines from them.

## Segments

Cut the stretch of the pack into segments without gaps:

- Video: 15 to 60 seconds each.
- Novel: 3 to 15 paragraphs each.
- Comic: 1 to 3 pages each.

For every segment:

- `summary`: one or two sentences on what happens. These are notes for whoever writes the comments, so be specific: names, actions, relations.
- `mood`: the mood of the whole segment, exactly one.
- `characters`: who is there, named the way viewers would. If a name has not come up yet, describe them ("the guy in the red coat").
- `quotes`: **lines from the work** worth repeating. They have to be in the subtitles or the text. If the work is in another language, use the line of the official English version if you know it, otherwise leave it empty.
- `beats`: see below.

## Beats

A beat is the moment when everybody types at once. Beats give the whole set its rhythm:

- before a beat, rewatchers warn the others
- at the beat, the density peaks
- for about ten seconds after it, everybody reacts to it

How to write one:

- `t` is the moment itself, not the start of the segment.
- `type`, the closest of: funny, touching, sad, sweet, hype, tense, scary, awkward, absurd, epic, twist, gross, cute, angry, quote (an iconic line), climax.
- `note` says who did what and how viewers will react. For example "the cat pushes the full glass off the table, the owner dives for it in slow motion and misses; people will lose it".
- `intensity`: 1 a small joke or detail, 2 a clear highlight, 3 an iconic moment that floods the chat. Only a few 3s per work, or they mean nothing.
- A quiet segment may have none. For a video, 1 to 3 beats a minute is normal, fewer for slice of life.

## About the work (meta)

- `synopsis`: the plot in three to five sentences. Spoilers are fine, only the writer reads this.
- `characters[].name` and `nicks`: in Latin letters, the way English-speaking viewers write them (short forms, jokes, fandom names). Comments use them as they are.
- `circles`: 1 to 3 of `general / anime / games / film / remix / sports / tech / life / music / novels / food`. They decide which memes come up.
- `audience`: one sentence on who watches this and what they laugh about.
- `tone`: for example "silly slapstick", "bleak", "cozy".
- `source_material`: the original if this is an adaptation, an empty string `""` for original work. Without it nobody will write "the book did it better".
- `romance`: `true` if there is romance or something to ship, otherwise `false`. With `false` there are far fewer shipping comments, though never none.

## Without pictures or without subtitles

- A video without subtitles: work out relations and plot from the pictures, and write "probably" where you are not sure.
- A model that cannot see pictures: use only the subtitles, keep the summaries careful, and put beats where the lines clearly carry tension.
