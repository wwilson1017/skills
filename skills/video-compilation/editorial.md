# Editorial rules

These rules are the method. They carry over to any set of short clips people post. "Primary language" and "second language" are `languages.primary` and `languages.second` in `config.json`. With one language only, leave out `caption2` and add no subtitles.

- **Everyone stays; nobody is dropped for time.** Trim each clip to problem → fix → result, keeping the poster's thinking. Cut dead air, repeats and fumbles. Speed silent stretches up to 2×.
- **Length ≤ `max_seconds`** (5:00 unless set), including the 4 s title and 3 s end card. A short video is fine. More than two videos' worth waiting → trim everyone harder.
- **Report-style posts** (a book report, a course recap) run about 20 s: who read what (title and author), the rating, one takeaway, "thank you." The rest goes.
- **Order:** as posted, with report-style posts last. Posts that show someone else's idea ("not mine, but look at this") stay in.
- **Names:**
  - The name people go by plus their last name, from the source adapter. Never invent or guess a name. A post without a full name stops the build until someone supplies it.
  - Helpers named in the post or the video get credit in the caption ("With Robin Hale").
- **Name card + caption** for the first 4.5 s of each clip. The caption says what the clip *shows*, in the primary language, then the second language in italics (`caption2`). Not just the post's text: "Finally done!" becomes "the bike rack now holds six bikes instead of three."
- **Before/after labels:** red over the stretches that show the "before" and green over the "after", with the text from `look.before` and `look.after` (both languages on one label works well: `AVANT · BEFORE`). A long "after" gets labelled chunks of about 10 s, not a minute.
- **Subtitles:**
  - Speech in the primary language gets subtitles in the second language; speech in the second language gets subtitles in the primary one. Natural phrasing, not word for word, ≤ ~70 characters a line, split at phrases using the word timings.
  - When the poster burned in their own subtitles: both languages → add none; one language only → add the other with `"sub_margin_v": 200` so it sits above theirs.
- **The transcript mishears names and jargon; the frames are the truth.** "Shadow bored" is a shadow board and a "talk wench" is a torque wrench. Check every product, place and person against the frames and the post.
- **Skip** text-only and link-only posts, bot posts, and posts an earlier compilation already covered (compare frames).
- **Photos:** 5 s each with a slow zoom, and light music under photos only (`"music"` in the edit).

## Writing the edit

`render.py`'s docstring is the format. Times in `keep`, `subs` and `labels` are on the source clip's clock, so the `word@seconds` that `prep.py` prints can be used as they come; `render.py` maps them onto the trimmed, sped-up result.

```json
{"title": "Highlights for 3/14/26", "names": ["Avery Stone", "Morgan Reyes"], "out": "Highlights_3-14-26.mp4",
 "music": "/path/to/track.mp3", "max_seconds": 300,
 "look": {"kicker": "TEAM HIGHLIGHTS", "end_kicker": "POST YOURS", "before": "AVANT · BEFORE", "after": "APRÈS · AFTER"},
 "clips": [
  {"src": "raw/0314_0905_avery.mp4", "name": "Avery Stone",
   "caption": "The paint cans are sorted by colour", "caption2": "Les pots de peinture sont triés par couleur",
   "keep": [[2.0, 9.5], [14.0, 31.0, 2.0], [31.0, 38.5]],
   "labels": [[2.0, 9.5, "before"], [31.0, 38.5, "after"]],
   "subs": [[2.4, 5.1, "Avant, il fallait ouvrir chaque pot."]]},
  {"image": "raw/0314_1140_morgan.jpg", "dur": 5, "name": "Morgan Reyes",
   "caption": "Every bin is labelled", "caption2": "Chaque bac a son étiquette"}]}
```
