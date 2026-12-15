---
name: pause
description: "Park this Claude Code session on a \"Paused sessions\" web page (a card with what it was doing and the next step) and close its herdr tab, so it can be reopened later with one tap, from any browser or phone, instead of leaving the tab open. Use when the user types /pause, says \"pause this session\", \"park this\", or \"I'm done with this for now\"."
---

# /pause

Parks the session. A card goes on your Paused sessions page, and the tab closes when this turn ends. Nothing is compacted. **Resume** on the card, tapped from any browser or phone, reopens the full conversation in a new herdr tab on the machine it ran on, in its old workspace and under its old tab name.

## Steps

1. Write three short lines from the conversation, in plain words the user can scan weeks later:
   - **title**: what this session is about, at most 60 characters. Use the tab name when it already says it.
   - **state**: where it stands, at most 200 characters: what's done, what's open, and what's blocked on whom.
   - **next**: the first thing to do on resume, at most 120 characters. Leave it out if the work is finished.
   No secrets, passwords or private message text: the page is unlisted, not secret.
2. Run it. It needs `CLAUDE_CODE_SESSION_ID`, which Claude Code sets for Bash:
   ```
   python3 <this skill's folder>/sessions.py pause --title "…" --state "…" --next "…"
   ```
   Add `--keep` when the user asked to list it but leave the tab open.
3. Reply in two lines: the page address, and that the tab closes now. Don't start any more work: the pane closes as soon as the turn ends.

If it fails with "no ~/.config/pause-sessions.json", tell the user to do the setup below once.

## How it works

The page is a [Simple Sites](https://simplesites.app) page whose data is in collect mode. Each card is a record the owner writes.

- **Resume** and **Remove** post a small request (`{op, session, nonce}`) to the page's data. Any browser can do this, and no login is needed.
- A watcher on one always-on machine, **the hub**, polls for these requests. It acts on each within a few seconds and posts an answer, which the page shows under the card.
- The hub reaches every other machine through herdr's machine profiles (`herdr --machine <name>`). So only the hub needs anything running, and nothing has to be installed on the phone.
- On Resume, the hub opens a new tab with `claude --resume <id>`. If that session is already open, the hub switches to its tab instead.

## Setup (once)

1. On every machine that pauses, plus the hub, install these:
   - herdr and Python 3.9+.
   - A Simple Sites agent link in `~/.config/simplesites/link`, with `chmod 600`. Get the link from the Simple Sites app.
2. On the hub, run `python3 sessions.py setup --hub <name>`. It publishes the page and writes `~/.config/pause-sessions.json`. Copy that file to every other machine that pauses.
3. Name the machines so the hub can reach them:
   - Each machine's name is `$PAUSE_MACHINE`, or else its short hostname in lower case.
   - On the hub, each name must be a herdr machine profile.
   - Optionally, add `"ssh": {"<name>": "user@host"}` to the config. Then each card's **Copy command** gives an ssh line to paste when the hub isn't listening.
4. Keep the watcher running on the hub: `python3 sessions.py watch`.
   - **macOS:** use a LaunchAgent with `KeepAlive` and `ProgramArguments` `/usr/bin/python3 /path/to/sessions.py watch`.
   - **Linux:** use a `systemd --user` service with `Restart=always`.
   - Restart it after changing `sessions.py`.

## Other commands

- `sessions.py resume <id>` and `sessions.py dismiss <id>` do the same as the page's buttons, from a terminal.
- `sessions.py render` rebuilds the page.
- The dot at the top of the page shows whether the hub's watcher has checked in during the last 90 seconds.

## Limits

- Anyone holding the page address can press Resume or Remove. That can only open a parked session in a tab on your machines, or hide a card. The watcher takes nothing from a request except the op and a session id that's already on the page, and it ignores requests older than two minutes.
- A session you resumed some other way (`claude --resume` by hand) stays on the page until you pause it again or remove it.
- If the hub is down, use Copy command.
- A session started in a folder Claude hasn't been told to trust opens at the trust question. Answer it in the tab.
