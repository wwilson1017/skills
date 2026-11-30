---
name: morning-meeting
description: Set up a daily Lean morning meeting on Simple Sites (GTD suite) - an imported deck becomes a template, each host gets a Builder page that publishes that day's deck, and Next Up tracks whose turn it is. Use when someone wants a morning meeting, daily huddle or stand-up deck that different people build each day.
---

# Morning meeting

The meeting is a set of Simple Sites pages, no app. Setup happens in chat; after that, each day a host fills in their Builder page and presses Finish, with no account and no AI. Read `kit/lean.md` before drafting a template: it has the Lean background and how agenda segments map to slides.

| Page | Data | Who gets the link | Holds |
|---|---|---|---|
| Setup | off | the owner only, never linked from any page | the Store's owner key, every Builder link |
| Store | owner (visitor POSTs refused) | Builders (read) | owner records: the template, Next Up edit ops, the today record |
| Events | shared | Builders, and every published deck | `presented` events only |
| Builder (one per host) | collect | that host | its own `finish_url`; nothing secret |
| Meeting (the template) | off | nobody: only filled copies are seen | the deck engine, `render.js`, the Events URL |

Kit files are in `kit/` (the pages, `render.js`, `rules.js`, `nextup.js`, `lean.md`); everything setup needs is in that one folder. `tools/setup.py` creates the pages and fills them in.

## Setup

1. **Account.** Check that Sites and Projects are on. Ask the person to turn on **Settings → Page addresses → Own address for each page** in Simple Sites (an AI can't). Folder sites and own addresses also need the server's content domain and file store.
2. **Import the old deck.** Unzip the PPTX and run deck's importer, then move the pictures out onto an assets folder site:
   ```sh
   python3 ../deck/tools/pptx2slides.py unzipped/ 1 12 import/slides.html
   python3 ../deck/tools/fillable.py extract import/slides.html import/out
   python3 ../deck/tools/fillable.py publish import/out meeting-assets
   ```
   `import/out/template.html` now points at absolute picture URLs, with no image bytes inside. Take each picture slide's `src` from it.
3. **Draft the template** with the person from their old deck and `kit/lean.md`, as `meeting.json` (see Slide rules below):
   ```json
   {"title": "Morning meeting", "schedule": [1,2,3,4,5], "hosts": ["Ana", "Ben"], "from": "2026-12-01",
    "slides": [{"type": "text", "title": "Good morning", "text": "Safety first\nThree things today", "filled_by": "host"},
               {"type": "video", "title": "Opening video", "filled_by": "host"},
               {"type": "video", "title": "Safety video", "youtube": "https://www.youtube.com/watch?v=…", "when": [1], "filled_by": "video", "advance": true},
               {"type": "board", "title": "Safety", "board": "safety", "filled_by": "board"},
               {"type": "quote", "title": "Quote of the day", "filled_by": "host"},
               {"type": "today", "title": "Today's priorities", "section": "starred", "filled_by": "done"},
               {"type": "text", "title": "Waste of the day", "filled_by": "rotating", "items": ["Defects", "Overproduction", "…"]},
               {"type": "picture", "src": "https://meeting-assets-….pages…/abc.png", "alt": "Hero wheel", "when": "first", "filled_by": "done"},
               {"type": "text", "title": "Thank you", "nextup": true, "filled_by": "done"}]}
   ```
   The last slide is the closing slide. `nextup: true` fills it with who is next.
4. **Create, then populate:** `python3 tools/setup.py <agent-link-file> meeting.json state.json`. It:
   - publishes Store, Events, Meeting, Setup and one Builder per host with placeholder content, to learn their ids and URLs;
   - mints the Store's owner key (`SITE_OWNER_KEY`) and links each Builder to Meeting (`SITE_TEMPLATE`);
   - publishes Meeting with `render.js` inlined and **only** the Events data URL;
   - publishes each Builder with the Store and Events data URLs, its own absolute `finish_url` (a relative path on an own address goes to the content host, which refuses POSTs), the host's name, and a copy of the deck for Preview that has no Events URL;
   - publishes Setup with the Store URL, the owner key and every Builder link;
   - writes the template and the first Next Up op (`roster`) as Store owner records.

   `state.json` holds the owner key and is written mode 600. Give the owner the Setup link and each host their Builder link. Never put the Setup link on another page.
   Every run also fetches Thomas Riner's Lean video library for the Builders' video picker (see below).
5. **Today record:** build it and write it (see below). On Claude Code, offer `/schedule` to refresh it every meeting morning.

## Slide rules

Each template slide has a **when** and a **filled_by**. A date whose weekday isn't in the template's `schedule` has no meeting: the Builder says so and won't publish. On a meeting day the Builder shows only the slides due, one step each, with a live preview of that slide.

| `when` | Due |
|---|---|
| `"daily"` (or left out) | every meeting |
| `[1, 3]` | those weekdays (0 is Sunday) |
| `"first"` | the first meeting of the month: the first day of the month on a `schedule` weekday (Mon–Fri meetings in a month starting on Saturday: the 3rd) |

| `filled_by` | The host… |
|---|---|
| `"host"` | fills it in: `text` (title, words, up to 4 photos), `picture` (one photo), `video` (a YouTube or TikTok link, or one picked from the library), `quote` (quote, who said it, questions, or one of the AI's ideas) |
| `"done"` | sees "Done for you": fixed words or a picture, a `today` slide (a `section` of the today record), or the closing `nextup` slide |
| `"rotating"` | sees "Done for you": one of `items`, moving on one each meeting the slide is due, counted from the template's `from` |
| `"video"` | sees "Done for you": a fixed `youtube` link; `"advance": true` moves on when it ends |
| `"board"` | sees "Done for you": a live board (below) |

A template without `filled_by` (slice 1) treats pictures, boards and the closing slide as done for you and the rest as the host's.

The host can add their own slides after any step: words and pictures, or a video. They lay themselves out: a few lines are centred, a longer list is a list, words with pictures sit side by side, pictures alone fill the slide (2–4 make a collage). Photos are shrunk in the browser to WebP. The record Finish sends is frozen: the resolved slides, never a reference to the template, so a later template edit never changes a published deck. The owner edits the template as JSON on the Setup page.

## The today record (GTD data)

One Store owner record that hosts build slides from. Hosts see it; deck holders don't (only what a host puts on a slide). Build it with the suite's MCP tools, for the meeting date:

| `sections` key | From |
|---|---|
| `starred` | `todo_list` starred next actions (today's priorities) |
| `calendar` | `calendar_list` for today: time and title |
| `waiting` | `todo_list` status `waiting_for`: who, what, since when |
| `wins` | `todo_changes` since yesterday: to-dos done yesterday |
| `checkins` | `activity_list`: today's check-in questions and the answers given |

```json
{"kind": "today", "date": "2026-12-01", "sections": {"starred": ["Ship the holiday order"], "calendar": ["9:00 Supplier call"],
 "waiting": ["Lid quote from the supplier (since Nov 24)"], "wins": ["3S of dry storage done"], "checkins": ["…"]}}
```

Each item is one short line; leave out anything private the room shouldn't see, and ask the owner which projects or areas count when the list is long. Write it with `python3 tools/setup.py <agent-link-file> meeting.json state.json --today today.json`, or over MCP with `site_data_add` on the Store page. The Builder shows how old the latest one is, and uses it only when its `date` is the meeting date: a record for another date, or one with no `date`, is shown as stale and its slides stay empty, so old GTD data is never published. Always set `date`. On Claude Code, offer `/schedule` for a daily refresh on meeting days, shortly before the meeting.

## Quote ideas

When asked (or on the same schedule), suggest 3–5 quotes and 2–3 discussion questions each for the host to choose from:
- **Real people only**, with a source a host can open (a book page, an interview, Wikiquote). Never invent or paraphrase a quote, and drop any you can't source. Lean thinkers (Ohno, Deming, Akers) and the company's own values fit well.
- Write `{"kind": "ideas", "date": "…", "quotes": [{"text": "…", "by": "…", "source": "https://…", "questions": ["…"]}]}` with `setup.py … --ideas ideas.json` or `site_data_add` on the Store.
- The host picks one on the quote step, edits it, or writes their own. Nothing is put on a slide without the host choosing it.

## Learning videos: Thomas Riner's library

Thomas Riner keeps a finder of about 11,000 Lean videos at https://thomasriner.com/lean-farming-innovation/, and he OK'd fetching it. Its page carries the library as JSON (`<script type="application/json" id="tr-catalog">`). Each setup run fetches it, keeps only YouTube videos as `[id, title, [categories]]`, and embeds that (about 0.9 MB) in each Builder when Builder plus library fits the account's page limit (`page_bytes` from HELP) and a 4 MiB MCP request. Every result in the picker credits him and links to his finder. When the fetch fails or it doesn't fit, the video step links out to his finder instead. The library is never stored in this repo or in `state.json`.

Without `setup.py` (an AI with only MCP), fetch his page with a browser-like `Accept: text/html`, trim it the same way (`trim_catalog` in `tools/setup.py`), and put it in the Builder's `__CATALOG_JSON__` slot, or `null` for the link out.

## Board slides (Safety, OFI, Henkaten)

A slide `{"type": "board", "title": "Safety", "board": "safety"}` shows a Projects board live: its open cards with their owner, a **+ Add** form (title, optional owner) and a **Done** button per card. It talks to the board through a **board link** (`BOARD_LINK` / `board_link`, main agent link only), a public address that reaches that one board and nothing else. Anyone holding the deck can add and close cards; that is the room workflow.

- `setup.py` gets or creates only the boards the slides use (Safety, OFI, Henkaten), by name: a second meeting reuses them, and `"boards"` in `meeting.json` renames them. It gets each board's link, minting one if it has none. If a project of that name is archived, setup stops and says so: restore it in Projects or rename it. The links go into Meeting and the Builders' Preview copy. They are in `state.json` as `boards`.
- An owner is the card's first notes line, `Owner: <name>`; no other notes leave the board.
- In Builder Preview the slide only reads: + Add and Done are disabled.
- Turn a link off (or make a new one) from the board's ••• menu → **Share link**, or `BOARD_LINK` with `off` / `rotate`. Published decks then show "Link turned off". `setup.py … --boards` republishes Meeting and the Builders with the current links (minting one where a link is off); re-Finish today's deck to give it the new link.

## How it works

- **Builder:** one step per due slide. Preview renders the real deck in a sandboxed frame at the current step and makes no writes; it reads each board once. Videos show as a thumbnail and a link. The size meter measures the exact request body against 300,000 bytes and blocks Finish over it. Drafts are kept on the device per date (localStorage, which needs Own address; without it the page still works and says the draft isn't kept). Finish posts to `finish_url` and shows the new address or the server's error. The same date again updates the same page.
- **Videos:** YouTube plays in the deck, keeps the clicker working, and can move on when it ends. TikTok plays in its own player and is advanced by hand. A TikTok short link (`vm.tiktok.com`) can't be read in the browser: paste the full `tiktok.com/@name/video/…` link.
- **Meeting:** on the closing slide, on or after the record's date, it posts `{kind: "presented", date, host}` to Events once per browser. The flag is set only after the POST succeeds.
- **Next Up** (`kit/nextup.js`) is replayed from zero on every load: the Store's owner ops in id order, plus the presented events. The first valid event per date wins, and records with the wrong `by` are ignored. Setup sends each change as its own op (move up or down, out, back in, add, remove, mark presented or not, start a new rotation), so two tabs can't lose an edit. The Builder lists who is up; the closing slide names the next hosts after today's.

## Adding a host

`python3 tools/setup.py <agent-link-file> meeting.json state.json --add-host <name>` publishes a fresh Builder for them (linked to Meeting, with the Store, Events, `finish_url` and board links), adds them to Next Up with an owner op, records them in `state.json`, and republishes Setup with their link. Add the name to `meeting.json`'s `hosts` too, so a later `--repair` keeps them. If it stops part-way, run it again. Setup's own Add host only offers people who already have a Builder link (someone removed from the rotation); a brand-new name always comes through the AI, so nobody can come up next without a page to build from.

## Revoking a host

`python3 tools/setup.py <agent-link-file> meeting.json state.json --revoke <host>` unpublishes that host's Builder and **moves the Store**. It publishes a fresh Store, copies the owner records over with owner-key writes (the latest template, every Next Up op in order, the latest today record), adds a `remove` op for the host, mints a new key, and republishes Setup and the other Builders with the new Store URL. Then it unpublishes the old Store, so the host's saved copy of the Store URL stops answering. Hand the owner the same Setup link; the other hosts keep their Builder links.

## Clearing presented history

Clearing the Events page's data (`clear_data`) resets Next Up, but a browser that already presented a date keeps its once-per-date flag, so it won't send that date's event again. That is accepted: clearing history means starting over. To count such a date, mark it presented in Setup.

## After a restore

A restore turns every grant off: Builders stop publishing and the old owner key is dead. Confirm the current hosts with the owner in chat, never from the restored Setup page, then put them in `meeting.json` and run `python3 tools/setup.py <agent-link-file> meeting.json state.json --repair`. A restore can delete pages made after the snapshot and bring retired ones back published, so `--repair` trusts no page id: it copies the newest Store that still exists (from the `retired` list in `state.json`) to a fresh Store under a new key, unpublishes every current and retired Store and Builder, publishes fresh Builders, and republishes Setup and Meeting. `state.json` is rewritten after each step; if a run stops part-way, run it again.
