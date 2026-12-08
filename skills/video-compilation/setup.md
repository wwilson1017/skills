# Setup interview

Run this once, when there is no `config.json` or the owner types `setup`. At the end there is a tested config, working adapters and a first dry run the owner has watched.

**How to ask:** one question at a time, with your recommended answer first and a one-line why. Wait for the answer. Look up anything you can find yourself instead of asking. After each answer, write it into `$CFG/config.json` (copy the shape from [config.example.json](config.example.json), leave out what doesn't apply), so an interrupted interview resumes at the first missing key. If `config.json` already exists, show what is set and ask only about what the owner wants to change.

**Secrets:** never ask for a token, key or webhook URL in the chat. Create `$CFG` with mode 700 and `$CFG/secrets.json` with mode 600, tell the owner which key to fill in, and let them edit the file. Check that a secret works by using it, never by printing it.

`$SK` is this skill's folder and `$CFG` is `~/.config/video-compilation`.

## 0. Prove the engine (no question)

Run `python3 "$SK/tools/demo.py" <scratch folder>` and look at the result. It needs Python 3.9+ and an ffmpeg with the `ass` and `drawtext` filters; the error says how to get one. On macOS, `brew install ffmpeg-full` is keg-only and sits beside the regular ffmpeg; run `brew upgrade ffmpeg` afterwards, because it upgrades libraries they share. On Windows, use `python` (or `py`) wherever this says `python3`; `python3` there is often the Microsoft Store stub.

## 1. Where do the videos and photos come from?

Slack, Microsoft Teams, Zoho Cliq, Discord, a shared Drive or Dropbox folder, email, a YouTube playlist, something else? Then which channel, folder or address, and whether the people posting know their clips will be compiled and shared.

- **A folder** (local, or synced by Dropbox, Google Drive, Syncthing or rclone): use `folder.py`. Set `source.adapter` and `source.folder`. Files are named `Full Name - what it shows.ext`.
- **Anything else:** write an adapter in `$CFG/adapters/` to the contract in [adapters.md](adapters.md). Read the service's current API docs first; don't write it from memory. Ask for the narrowest read-only access that can list messages, download files and look up full names. Starting points:

| Source | Usual route | Watch for |
|---|---|---|
| Slack | Bot token; channel history, file download, user lookup | The bot must be in the channel. File links need the token in a header. |
| Teams | Microsoft Graph; channel messages, files in SharePoint | Usually needs an admin's consent. |
| Zoho Cliq | OAuth; channel messages, attachments, users | Attachments need their own scope. |
| Discord | Bot token; channel messages, attachments | Attachment links expire, so download at pull time. Display names are often not full names. |
| Email | IMAP on a mailbox made for this | Phones shrink videos sent by email. |
| YouTube playlist | `yt-dlp` on a playlist the owner has the rights to | The uploader's channel name is often not a person's name. |

If the source can't supply full names, keep a `names` map in `config.json` (handle → full name) that the owner fills in, and have the adapter stop on anyone missing from it.

**Test it:** pull the last few days into a scratch folder, and show the owner the names, times and comments.

## 2. Where does the finished compilation go?

YouTube, Vimeo, a Drive folder, a file share? Recommend YouTube, unlisted: it plays everywhere and the link is easy to share. Say plainly that anyone with an unlisted link can watch it. If that is too open, use a Drive folder or file share that only the right people can read.

For YouTube: which channel, and which playlist (optional)? Pin both IDs. For anything else, write a publish adapter to the contract.

## 3. How does it upload?

- **The platform's API (recommended).** For YouTube, follow [youtube.md](youtube.md) → *Set up the API* step by step, and read its lessons first. Two of them decide the setup: don't leave the OAuth app in Testing, and a new API project may have its uploads forced to Private until Google audits it.
- **Browser automation with a signed-in profile.** It works without an API project, but it is fragile: Google signs the browser out, and page changes break it. Best as `publish.fallback`.

**Test it:** run the adapter's `check`. Then, only with the owner's yes, upload the demo video, confirm its privacy, and delete it with the adapter's `delete`. For YouTube this is the only way to find out whether the project is locked to Private.

## 4. Where is the link shared, and as whom?

Which channel or chat, and which bot or webhook? It must post as a bot, never as a person. And where do the owner's private notes go (build notes, alerts)?

- **Slack, Discord, Mattermost, Google Chat:** use `webhook.py`. The owner creates one incoming webhook for the audience and one for themselves and puts them in `secrets.json` as `SHARE_WEBHOOK_URL` and `NOTIFY_WEBHOOK_URL`. `share.field` is `text`, or `content` for Discord. If the service wants a different JSON shape (Teams may want a card), write an adapter.
- **Anything else** (email, SMS, an internal page): write a share adapter to the contract.

Agree on `share.message`. `{title}`, `{url}` and `{names}` are filled in at each build.

**Test it:** send one `notify` to the owner. Show the audience message with `post` without `--send`; don't post a test to the audience.

## 5. When?

Time zone, then the days and times for the three slots:

- **build:** leave an hour for a full video.
- **share:** recommend 1–2 hours after the build, so the owner can say `redo` or `hold`.
- **check:** early on build days, before the build, when the owner is around to fix a sign-in.

Is the video dated the day it is built (`title_date: "today"`) or for the next working day (`"next_workday"`, for a video shown the next day)?

## 6. How long, at most?

Recommend 5:00 (`max_seconds: 300`). People stop watching longer ones.

## 7. Which languages?

The language most posts are in (`languages.primary`) and the one to subtitle into (`languages.second`, or `null` for no subtitles). Speech in the second language gets subtitles in the primary one. The shipped fonts cover Latin letters only; for another script, put a font that has it in a copy of `tools/fonts/` and change `HEAD` and `BODY` in `render.py`.

Transcripts come from the OpenAI Whisper API, so the owner adds `OPENAI_API_KEY` to `secrets.json`. The clips' audio is sent to OpenAI; say so. Without a key, run `prep.py --no-transcribe` and edit from the frames alone, with no subtitles.

## 8. What should it look like?

- **Title format**, for example `Highlights for {M}/{D}/{YY}`.
- **The small line** above the title, the end card's text and the background colour (`look`).
- **Before/after labels:** their wording, in one language or both.

## 9. Music under photos?

Recommend one quiet instrumental track they have the rights to, such as one from the YouTube Audio Library that needs no credit. It plays under photos only. `null` means silence.

## Finish

1. Read the config back in a few lines and get a yes.
2. Ask where the first video should start, and write `state.json` with that cursor: `{"cursor": {"id": "<post id>", "time": "<ISO time>"}, "videos": {}}`. With `"id": null`, pull with `--since <time>` alone.
3. Run `--dry-run` on real posts and have the owner watch the result. Put any change they ask for that should last into `config.json`.
4. Start the loop:
   - **Claude Code:** `/loop /video-compilation` in a session that stays open.
   - **A timer:** one line per slot that starts the agent with `/video-compilation --once`, in the configured time zone. Show the owner the lines before installing them. An unattended run needs its tool permissions allowed beforehand; allow only what the loop uses. Nobody is listening between timer runs, so the owner opens a session and types `/video-compilation redo <what>` or `/video-compilation hold`.
