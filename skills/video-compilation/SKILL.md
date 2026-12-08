---
name: video-compilation
description: "A standing loop that turns the short videos and photos people post (a chat channel, a shared folder, a mailbox) into one captioned compilation on a schedule: everyone credited by name, each clip trimmed to its point, subtitles in a second language, before/after labels. It publishes the video (YouTube unlisted by default), shares the link as a bot, and takes `redo` and `hold` from the owner. A first-run setup interview wires the source, the destination and the share step. Use when the user says 'video compilation', 'compile the clips people post', 'highlights video', 'weekly recap video', or wants posted clips cut into one video on a schedule."
---

# Video compilation

People post short clips and photos: an improvement at work, a finished job, a class project, a week of club highlights. This skill is the standing maker that turns them into one short video on a schedule, publishes it, and shares the link. Only the edit needs your judgment (what to keep, what the caption should say, who to credit). The tools do the rest.

Args: `[--once] [--dry-run] [setup] [redo <what>] [hold]`

- `setup`: run the interview in [setup.md](setup.md). Also run it whenever there is no `config.json`.
- `--dry-run`: build and render only. No upload, no share, no owner note, state untouched. Tell the owner the file's path.
- `--once`: one tick, no re-arm.
- `redo <what>`, `hold`: see rule 3. They apply to the newest video in `state.json`.

Paths in commands assume `SK` is this installed skill's folder and `CFG` is the config folder, `~/.config/video-compilation` (or `$VIDEO_COMPILATION_HOME`).

## Standing rules

Change them only on the owner's word, and write the change into `config.json`.

1. **Queue.** Each video takes every media post after the cursor (the newest post already used), oldest first, up to `max_seconds` (5:00 unless set) including the 4 s title and 3 s end card. What doesn't fit rolls to the next video. A short one is fine. More than two videos' worth waiting: trim everyone harder to catch up. No new posts: no video (journal it, tell the owner).
2. **Schedule.** Three slots from `config.json`: **build**, **share** (later the same day, so the owner has time to look), and **check** (early, before the next build). Nothing happens outside them.
3. **Publish without asking.** Upload to the pinned destination at the configured privacy, then tell the owner. If the owner types `redo <what>`, fix the edit, re-render, upload the new one, delete the replaced upload (it is yours), and update state and the owner. If the owner types `hold`, don't share at the share slot.
4. **Editorial rules** are in [editorial.md](editorial.md). Read them on a cold start and follow them every build. In short: everyone stays, trimmed to problem → fix → result; real names, never invented; subtitles in the second language; the frames beat the transcript.

## Hard lines

- **The source:** read and download only. Never post, edit, react or delete there.
- **Sharing:** post only as the bot the share adapter uses, once per video, in the configured place. Never as a person, never signed as one. Alerts go only to the owner.
- **The destination:** only the pinned channel or account, at the configured privacy (unlisted unless the owner chose otherwise; never more public than `config.json` says). Delete only an upload this loop made: a `redo`'s replaced video or a same-day duplicate. Never touch other videos or other people's playlist entries.
- **Secrets:** never print a token, key or webhook URL, and never write one into the journal, a message or a repository. They live in `$CFG` in files with mode 600.
- **One loop only.** Two would use the same posts twice. Before moving it, run `--once` in the old place, then start it in the new one.

## Where things are

- **Tools:** `$SK/tools/`. `prep.py`, `render.py` (the edit format is in its docstring) and `demo.py`; in `adapters/`, the worked adapters `folder.py` (source), `yt_api.py` and `yt_studio.mjs` (publish) and `webhook.py` (share). The contract for adapters is in [adapters.md](adapters.md).
- **Config folder `$CFG`:**
  - `config.json` (written by the interview; every key is in [config.example.json](config.example.json))
  - `state.json`: `cursor` {id, time} and `videos[<date>]` {id, url, posts, seconds, share: posted | pending | held}
  - `journal.md`: one line per tick
  - `secrets.json`, `youtube-client.json`, `youtube-token.json`, `uploads.json`: mode 600
  - `shared.log` (links already shared) and `shots/` (screenshots of the signed-in upload browser; private)
  - `adapters/`: adapters the interview wrote for this setup
- **Adapters:** `source.adapter`, `publish.adapter` (and `publish.fallback`) and `share.adapter` in `config.json` each name a file, looked for in `$CFG/adapters/` first and then `$SK/tools/adapters/`. Run them with `PYTHONPATH="$SK/tools"`, and Python ones with the interpreter in `python` (`config.json`), which has the Google libraries.
- **Work folder:** `<work_dir>/<date>/`, holding `posts.json`, `raw/`, `prep/`, `edl.json` and the finished mp4. Remove folders older than 14 days, one named folder at a time.
- **ffmpeg** must have the `ass` and `drawtext` filters; the tools find one or say how to get it. `python3 "$SK/tools/demo.py"` proves the whole engine on made-up clips. On Windows, use `python` (or `py`) wherever this says `python3`; `python3` there is often the Microsoft Store stub.

## A tick

1. Get the time in `schedule.timezone`. Pick the slot that is due (build, share or check). Nothing due within 10 minutes: go to step 6.
2. **Build.**
   - Work out the title's date (`title_date`: today, or the next working day when the video is shown the next day) and the work folder `D`.
   - Pull: `<source adapter> pull "$D" --after <cursor.id>` (if the adapter says that post is gone, or the cursor has no id, use `--since <cursor.time>` instead). Then `python3 "$SK/tools/prep.py" "$D"`.
   - **Look at every sheet in `$D/prep/` and read every transcript.**
   - Write `$D/edl.json`: the title from `title_format`, the names, `max_seconds`, `look` and `music` from `config.json`, and one entry per post. Then `python3 "$SK/tools/render.py" "$D/edl.json"`.
   - Check the finished video, and fix and re-render until it's right:
     - A frame sheet every 5 s, and look at all of it (name cards, labels, subtitles readable, nothing cut mid-word): `ffmpeg -reinit_filter 0 -i out.mp4 -vf "fps=1/5,scale=480:-2,tile=6x10" -frames:v 1 -update 1 check.jpg`. Keep `-reinit_filter 0`; without it the sheet can show only the last frames.
     - Video and audio the same length: `ffprobe -v error -show_entries stream=codec_type,duration -of csv=p=0 out.mp4`.
     - Loudness about −16 LUFS: `ffmpeg -i out.mp4 -af ebur128 -f null - 2>&1 | grep "I:"`.
   - Unless `--dry-run`: `<publish adapter> upload <mp4> --title "<title>" --description "<names>"`. It must print a `URL`. What its exit codes mean and what to do about each is in [youtube.md](youtube.md) → *Exit codes*. After a `redo`, delete the replaced upload with `<publish adapter> delete <id>`.
   - Tell the owner (`<share adapter> notify "…"`): the link, who's in it, what was trimmed or rolled over, and that `redo <what>` or `hold` typed in the agent's session (not as a reply to the note) changes it before the share slot.
   - Record the video in `state.json` and move the cursor to the newest post used.
3. **Share.** For today's build, unless held: `<share adapter> post <url> "<message>" --send` with the message from `share.message`. It skips a video already shared. Set `share` in state. If it fails, keep `share: pending`, tell the owner once, and retry at the next tick.
4. **Check.** `<publish adapter> check`. Exit 3: tell the owner now what to re-run, so a dead sign-in is fixed before the build instead of costing a video. Then retry anything still `pending`.
5. **Log.** A journal line, and the status line `🎬 <HH:MM> · <slot> · <date> · <n> posts · m:ss · ▶ <url or none> · share <posted|pending|held>` plus one line per thing waiting on the owner.
6. **Re-arm** unless `--once`: sleep until the next slot, an hour at most.
   - In Claude Code, start the loop with `/loop /video-compilation` and re-arm each tick with the wake-up tool.
   - Anywhere else, a timer (cron, launchd, systemd) runs one `--once` tick at each slot; the interview writes those lines.
