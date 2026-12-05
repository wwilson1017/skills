// Publish adapter, the fallback: upload through YouTube Studio in a real Chrome that the
// channel's owner signed in to once. Use it when the API can't (yt_api.py exit 3 or 6); it is
// fragile, because Google signs browser sessions out and Studio's page changes. youtube.md
// has how to start that Chrome and the lessons behind each wait below.
//
//   node yt_studio.mjs check                                   signed in, right channel? exit 3 = no
//   node yt_studio.mjs upload <mp4> --title "..." [--description "..."]
//   node yt_studio.mjs resume --title "..." [--description "..."]   finish a stranded Draft
//
// Prints "URL https://youtu.be/<id>" and "IN_PLAYLIST true|false|none"; exit 5 = uploaded but
// not in the playlist. The channel, playlist, privacy and Chrome's debug port come from
// config.json ("publish"). Each upload's id goes into uploads.json, so `yt_api.py delete`
// can remove it. Screenshots of every step land in <config folder>/shots/.
// Needs: npm install --prefix <this skill>/tools playwright-core
import { createRequire } from "node:module";
import { chmodSync, existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";

const require = createRequire(import.meta.url);
let chromium;
try { ({ chromium } = require("playwright-core")); } catch {
  try { ({ chromium } = require("playwright")); } catch {
    console.error("Install playwright-core beside this tool: npm install --prefix <skill>/tools playwright-core");
    process.exit(2);
  }
}

const HOME = process.env.VIDEO_COMPILATION_HOME || path.join(homedir(), ".config", "video-compilation");
const cfg = JSON.parse(readFileSync(path.join(HOME, "config.json"), "utf8")).publish || {};
const [cmd, ...args] = process.argv.slice(2);
const opt = (k, d) => { const i = args.indexOf(k); return i >= 0 ? args[i + 1] : d; };
const check = cmd === "check", resume = cmd === "resume";
const file = cmd === "upload" ? args[0] : null;
const title = opt("--title"), description = opt("--description", "");
const playlist = cfg.playlist_name, playlistId = cfg.playlist_id;
const visibility = (cfg.privacy || "unlisted").toUpperCase();
if (!String(cfg.channel_id || "").startsWith("UC")) {
  console.error("config.json publish.channel_id is not set: pin the channel before anything uploads"); process.exit(2);
}
if (!check && (!title || !(resume || (file && existsSync(file))))) {
  console.error("usage: yt_studio.mjs check | upload <mp4> --title ... | resume --title ..."); process.exit(2);
}

const SHOTS = path.join(HOME, "shots");
mkdirSync(SHOTS, { recursive: true });
let step = 0;
// isLocal: over CDP, Playwright refuses files above 50 MB unless told the browser is on this machine.
const browser = await chromium.connectOverCDP(`http://127.0.0.1:${cfg.cdp_port || 9222}`, { isLocal: true })
  .catch(() => { console.error("FAIL the upload Chrome is not running (youtube.md: The upload Chrome)"); process.exit(3); });
const page = await browser.contexts()[0].newPage();
page.on("dialog", d => d.dismiss().catch(() => {}));  // a beforeunload prompt means "stay", never "leave"
const shot = async n => page.screenshot({ path: path.join(SHOTS, `${String(++step).padStart(2, "0")}_${n}.png`) }).catch(() => {});
const bye = async code => { await page.close().catch(() => {}); await browser.close().catch(() => {}); process.exit(code); };
const fail = async (msg, code = 1) => { await shot("FAIL"); console.error("FAIL", msg); await bye(code); };
const norm = s => (s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
const progressText = async () => ((await page.locator("ytcp-video-upload-progress .progress-label, .progress-label")
  .first().textContent().catch(() => "")) || "").trim();

function recordUpload(id) {
  const p = path.join(HOME, "uploads.json");
  const ids = existsSync(p) ? JSON.parse(readFileSync(p, "utf8")) : [];
  writeFileSync(p + ".tmp", JSON.stringify([...ids, id]), { mode: 0o600 });
  chmodSync(p + ".tmp", 0o600);
  renameSync(p + ".tmp", p);
}

async function ensurePlaylist() {
  const trig = page.locator("ytcp-video-metadata-playlists ytcp-dropdown-trigger").first();
  if (((await trig.textContent().catch(() => "")) || "").includes(playlist)) { console.log("PLAYLIST already set"); return; }
  await trig.click();
  const dlg = page.locator("ytcp-playlist-dialog").last();
  const lbl = dlg.getByText(playlist, { exact: true }).first();
  await lbl.waitFor({ timeout: 20000 });
  const bb = await lbl.boundingBox();
  await page.mouse.click(bb.x - 20, bb.y + bb.height / 2);  // the checkbox left of the name; it toggles, hence the check above
  await page.waitForTimeout(1000);
  await shot("playlist");
  await dlg.getByRole("button", { name: /done/i }).first().click();
  await page.waitForTimeout(1200);
  if (!(((await trig.textContent().catch(() => "")) || "").includes(playlist))) await fail("playlist tick did not stick");
}

// Saving as Unlisted or Public before YouTube's checks finish strands the video as a Draft.
async function waitForChecks() {
  for (let t = 0; ; t += 10) {
    const txt = await progressText();
    if (/checks complete|no issues found/i.test(txt)) { console.log("PROGRESS", txt); return; }
    if (/copyright|issues? found/i.test(txt) && !/no issues/i.test(txt)) await fail(`YouTube flagged the video: ${txt}`);
    if (t % 60 === 0) console.log("PROGRESS", txt || "…");
    if (t > 2400) await fail("YouTube checks did not finish within 40 minutes");
    await page.waitForTimeout(10000);
  }
}

try {
  await page.goto("https://studio.youtube.com/", { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(4000);
  await page.waitForURL(/accounts\.google\.com|\/channel\/UC/, { timeout: 20000 }).catch(() => {});
  if (page.url().includes("accounts.google.com")) await fail("the upload Chrome is signed out of YouTube", 3);
  const name = ((await page.locator("#entity-name").first().textContent({ timeout: 20000 }).catch(() => "?")) || "?").trim();
  if (!page.url().includes(cfg.channel_id)) await fail(`the upload Chrome is on ${name}, not the pinned channel: switch account there`, 3);
  console.log("CHANNEL", name);
  if (check) await bye(0);

  if (resume) {
    await page.goto(`https://studio.youtube.com/channel/${cfg.channel_id}/videos/upload`, { waitUntil: "domcontentloaded" });
    await page.locator("ytcp-video-row").first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(3000);
    const rows = page.locator("ytcp-video-row");
    let row = null;
    for (let i = 0; i < Math.min(await rows.count(), 15); i++) {
      const r = rows.nth(i);
      const t = await r.locator("#video-title").textContent({ timeout: 5000 }).catch(() => "");
      if (norm(t) === norm(title) && (await r.getByText("Edit draft").count())) { row = r; break; }
    }
    if (!row) await fail(`no Draft row titled "${title}"`);
    await row.getByText("Edit draft").first().click();
  } else {
    await page.goto("https://www.youtube.com/upload", { waitUntil: "domcontentloaded" });
    const input = page.locator("input[type=file]");
    await input.waitFor({ state: "attached", timeout: 60000 });
    await input.setInputFiles(file);
  }

  const titleBox = page.locator("#title-textarea #textbox");
  await titleBox.waitFor({ timeout: 120000 });
  await page.waitForTimeout(1500);
  await titleBox.click(); await page.keyboard.press("ControlOrMeta+A"); await page.keyboard.type(title);
  if (description) {
    await page.locator("#description-textarea #textbox").click();
    await page.keyboard.press("ControlOrMeta+A"); await page.keyboard.type(description);
  }
  await shot("details");
  if (playlist) await ensurePlaylist();
  await page.locator("[name=VIDEO_MADE_FOR_KIDS_NOT_MFK]").first().click();
  for (let i = 0; i < 3; i++) { await page.locator("#next-button").click(); await page.waitForTimeout(1500); }
  await page.locator(`[name=${visibility}]`).first().click();
  await shot("visibility");

  const href = await page.locator("ytcp-video-info a, .video-url-fadeable a").first().getAttribute("href", { timeout: 60000 });
  const id = (href || "").split("/").pop().split("?")[0];
  if (!id) await fail("no video link in the dialog");
  console.log("ID", id);
  if (!resume) recordUpload(id);

  if (visibility !== "PRIVATE") await waitForChecks();
  for (let attempt = 0; ; attempt++) {
    await page.locator("#done-button").click();
    await page.waitForTimeout(3000);
    const stillChecking = page.getByText("still checking your content", { exact: false }).first();
    if (!(await stillChecking.isVisible().catch(() => false))) break;
    if (attempt >= 5) await fail("YouTube kept saying it is still checking");
    await page.getByRole("button", { name: "Go back" }).first().click();
    await page.waitForTimeout(60000);
  }
  // Saved once the upload wizard closes (a "Video published/processing" card may follow).
  await page.locator("ytcp-uploads-dialog #done-button").waitFor({ state: "hidden", timeout: 60000 }).catch(() => {});
  await page.waitForTimeout(3000);
  await shot("saved");
  await page.getByRole("button", { name: /^close$/i }).first().click({ timeout: 5000 }).catch(() => {});

  console.log("URL", `https://youtu.be/${id}`);
  if (!playlistId) { console.log("IN_PLAYLIST none"); await bye(0); }
  await page.goto(`https://www.youtube.com/playlist?list=${playlistId}`, { waitUntil: "domcontentloaded" });
  await page.waitForTimeout(5000);
  const inList = (await page.locator(`a[href*="${id}"]`).count()) > 0;
  console.log("IN_PLAYLIST", inList);
  await shot("playlist_check");
  await bye(inList ? 0 : 5);
} catch (e) { await fail(e.message.split("\n")[0]); }
