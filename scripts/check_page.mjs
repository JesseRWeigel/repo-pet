// Browser check for docs/index.html.
//
// Two rules shape this script.
//
// It launches its own Chromium rather than sharing one. A shared browser can be
// navigated away by another process mid-check, and the measurements then describe
// somebody else's page while still coming back green. Every evaluation below also
// re-asserts the page identity, so even an own-browser check cannot drift.
//
// It serves docs/ on a port the kernel picked (listen on 0) and asserts on the bytes
// that came back, not on the status code. A stale server already holding a fixed port
// answers 200 with an entirely different site.
//
// The interesting check is the last one: the page reimplements the mood ladder in
// JavaScript, so it can disagree with the Python classifier. This dumps the page's
// verdict for several hundred states and a separate Python step recomputes them.

import { createServer } from "node:http";
import { readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { dirname, join, normalize } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const DOCS = join(HERE, "..", "docs");
const OUT = process.argv[2];
if (!OUT) {
  console.error("usage: node check_page.mjs <verdicts-output.json>");
  process.exit(2);
}

// repo-pet has no dependencies of its own, so playwright-core is borrowed from wherever
// the caller has one. REPO_PET_NODE_MODULES names the directory that contains it.
// Resolving through createRequire keeps this working for a CommonJS package without
// putting a machine-specific path in the file.
const resolveBase = process.env.REPO_PET_NODE_MODULES
  ? join(process.env.REPO_PET_NODE_MODULES, "resolve-from-here.js")
  : join(HERE, "resolve-from-here.js");
let chromium;
try {
  ({ chromium } = createRequire(resolveBase)("playwright-core"));
} catch (err) {
  console.error("could not load playwright-core from " + resolveBase);
  console.error("set REPO_PET_NODE_MODULES to a directory containing node_modules/playwright-core");
  console.error(String(err.message));
  process.exit(2);
}

const TITLE = "repo-pet mood reference";
const failures = [];
const notes = [];

function check(ok, label, detail) {
  if (ok) {
    notes.push(`  ok    ${label}`);
  } else {
    failures.push(`${label}${detail === undefined ? "" : ` (${detail})`}`);
    notes.push(`  FAIL  ${label}${detail === undefined ? "" : ` (${detail})`}`);
  }
}

const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript" };

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  let rel = decodeURIComponent(url.pathname);
  if (rel.endsWith("/")) rel += "index.html";
  const path = normalize(join(DOCS, rel));
  if (!path.startsWith(normalize(DOCS))) {
    res.writeHead(403).end("no");
    return;
  }
  try {
    const body = await readFile(path);
    const ext = path.slice(path.lastIndexOf("."));
    res.writeHead(200, { "content-type": TYPES[ext] || "application/octet-stream" }).end(body);
  } catch {
    res.writeHead(404).end("not found");
  }
});

// Port 0 asks the kernel for a free port, so a stale server elsewhere cannot be
// mistaken for ours.
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
const port = server.address().port;
const base = `http://127.0.0.1:${port}/`;
notes.push(`  served docs/ on port ${port}`);

// Assert on the served bytes before a browser is anywhere near it.
const raw = await (await fetch(base)).text();
check(raw.includes(`<title>${TITLE}</title>`), "server returns our page, not someone else's",
  `first 60 chars: ${JSON.stringify(raw.slice(0, 60))}`);

const browser = await chromium.launch({
  executablePath: process.env.REPO_PET_CHROME || undefined,
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
});

const requested = [];
const consoleErrors = [];
const pageErrors = [];

async function open(context) {
  const page = await context.newPage();
  page.on("request", (r) => requested.push(r.url()));
  page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text()); });
  page.on("pageerror", (e) => pageErrors.push(String(e)));
  const response = await page.goto(base, { waitUntil: "load" });
  if (!response || !response.ok()) throw new Error(`navigation failed: ${response && response.status()}`);
  const title = await page.title();
  if (title !== TITLE) throw new Error(`wrong page loaded: ${JSON.stringify(title)}`);
  return page;
}

// Every probe returns { title, value } and every probe reads document.title itself, so
// the identity check and the measurement are one round trip. Checking the title in a
// separate call would leave a window in which the tab is navigated away between the two.
async function measure(page, probe, arg) {
  const result = await page.evaluate(probe, arg === undefined ? null : arg);
  if (!result || typeof result !== "object" || !("title" in result)) {
    throw new Error("probe did not return { title, value }");
  }
  if (result.title !== TITLE) {
    throw new Error(`page changed under us, title is now ${JSON.stringify(result.title)}`);
  }
  return result.value;
}

try {
  // ---- desktop, dark preference -------------------------------------------------
  let context = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    colorScheme: "dark",
    deviceScaleFactor: 1,
  });
  let page = await open(context);

  const ladder = await measure(page, () => {
    const rows = Array.from(document.querySelectorAll(".row"));
    const value = rows.map((r) => ({
      num: r.querySelector(".num").textContent,
      face: r.querySelector(".face").textContent,
      name: r.querySelector(".name").textContent,
      ascii: r.querySelector(".ascii").textContent,
      rule: r.querySelector(".rule").textContent,
      chip: r.querySelector(".chip").textContent,
      verdict: r.dataset.verdict,
    }));
    return { title: document.title, value };
  });
  check(ladder.length === 18, "ladder rendered all 18 moods", `got ${ladder.length}`);
  check(ladder.every((r) => r.face && r.ascii && r.rule && r.chip),
    "every ladder row has a face, an ascii face, a rule, and a status word");
  check(ladder.filter((r) => r.verdict === "win").length === 1,
    "exactly one row is marked as the winner",
    ladder.filter((r) => r.verdict === "win").map((r) => r.name).join(","));
  check(ladder.every((r) => ["shows", "outranked", "no match"].includes(r.chip)),
    "status is carried by a word, not by colour alone");

  const staticRows = await measure(page, () => ({
    title: document.title,
    value: document.querySelectorAll("#statictable tr").length,
  }));
  check(staticRows === 18, "static reference table has 18 rows", `got ${staticRows}`);

  const bodyBg = () => ({ title: document.title, value: getComputedStyle(document.body).backgroundColor });
  const darkBg = await measure(page, bodyBg);

  // Theme toggle must beat the dark media query in both directions.
  await measure(page, () => {
    document.documentElement.setAttribute("data-theme", "light");
    return { title: document.title, value: null };
  });
  const forcedLight = await measure(page, bodyBg);
  check(forcedLight !== darkBg, 'data-theme="light" overrides a dark OS preference',
    `${darkBg} -> ${forcedLight}`);

  await measure(page, () => {
    document.documentElement.setAttribute("data-theme", "dark");
    return { title: document.title, value: null };
  });
  const forcedDark = await measure(page, bodyBg);
  check(forcedDark === darkBg, 'data-theme="dark" still resolves dark', `${forcedDark}`);
  await measure(page, () => {
    document.documentElement.removeAttribute("data-theme");
    return { title: document.title, value: null };
  });

  // ---- the interaction actually works -------------------------------------------
  const clickPreset = async (name) => {
    await page.click(`.preset[data-preset="${name}"]`);
    return measure(page, () => ({
      title: document.title,
      value: {
        face: document.getElementById("petface").textContent,
        mood: document.getElementById("petname").textContent,
        rule: document.getElementById("petrule").textContent,
        winner: (document.querySelector('.row[data-verdict="win"] .name') || {}).textContent,
      },
    }));
  };

  const expectations = [
    ["fresh", "fed"],
    ["midedit", "working"],
    ["rebase", "tangled"],
    ["conflict", "conflicted"],
    ["hoard", "hoarding"],
    ["unpushed", "anxious"],
    ["newborn", "newborn"],
  ];
  for (const [preset, want] of expectations) {
    const got = await clickPreset(preset);
    check(got.mood === want, `preset "${preset}" shows ${want}`, `got ${got.mood}`);
    check(got.winner === want, `preset "${preset}" highlights the ${want} row`, `got ${got.winner}`);
  }

  // The steppers have to move the creature, or the controls are decoration.
  await page.click('.preset[data-preset="fresh"]');
  const petName = () => ({ title: document.title, value: document.getElementById("petname").textContent });
  const before = await measure(page, petName);
  await page.click('.stepper[data-for="unstaged"] button[data-step="1"]');
  const after = await measure(page, () => ({
    title: document.title,
    value: {
      mood: document.getElementById("petname").textContent,
      shown: document.getElementById("unstaged").textContent,
    },
  }));
  check(before === "fed" && after.mood === "working" && after.shown === "1",
    "a stepper changes both the readout and the creature", `${before} -> ${JSON.stringify(after)}`);

  const themeBefore = await measure(page, bodyBg);
  await page.click("#theme");
  const themeAfter = await measure(page, () => ({
    title: document.title,
    value: {
      bg: getComputedStyle(document.body).backgroundColor,
      attr: document.documentElement.getAttribute("data-theme"),
    },
  }));
  check(themeAfter.bg !== themeBefore && themeAfter.attr === "light",
    "the theme button flips the page", `${themeBefore} -> ${JSON.stringify(themeAfter)}`);

  // ---- cross-check the page's classifier against the Python one -----------------
  const verdicts = await measure(page, () => {
    const rand = (() => {
      let seed = 20260726;
      return () => {
        seed = (seed * 1103515245 + 12345) % 2147483648;
        return seed / 2147483648;
      };
    })();
    const pick = (arr) => arr[Math.floor(rand() * arr.length)];
    const blank = {
      staged: 0, unstaged: 0, untracked: 0, conflicts: 0, stash: 0,
      ahead: 0, behind: 0, has_commits: true, on_default: false,
      detached: false, rewritten: false, in_progress: null, tests: null, age: 100,
    };
    const out = [];

    // One deliberate state per mood first. Random sampling alone leaves the bottom of
    // the ladder almost unvisited: "content" and "ecstatic" turned up two or three times
    // in six hundred draws, which is not a comparison, it is a coincidence.
    const seeds = [
      { has_commits: false },                              // newborn
      { conflicts: 1 },                                    // conflicted
      { in_progress: "rebase" },                           // tangled
      { detached: true },                                  // adrift
      { rewritten: true },                                 // dizzy
      { unstaged: 1, age: 8 * 86400 },                     // sick
      { untracked: 25 },                                   // buried
      { tests: "fail" },                                   // glum
      { tests: "pass" },                                   // ecstatic
      { stash: 3 },                                        // hoarding
      { behind: 2 },                                       // curious
      { ahead: 6 },                                        // anxious
      { unstaged: 1, on_default: true },                   // nervous
      { ahead: 2 },                                        // eager
      { unstaged: 1 },                                     // working
      {},                                                  // fed
      { age: 4 * 86400 },                                  // sleepy
      { age: 7200 },                                       // content
    ];
    seeds.forEach(function (patch) {
      const s = Object.assign({}, blank, patch);
      out.push({ signals: s, mood: window.repoPet.classify(s) });
    });

    // The high-precedence states are made rare on purpose, for the same reason.
    const rare = (value, oneIn) => (rand() < 1 / oneIn ? value : null);
    for (let i = 0; i < 600; i++) {
      const has_commits = rand() < 0.94;
      const s = {
        staged: pick([0, 0, 0, 1, 3, 9, 25]),
        unstaged: pick([0, 0, 0, 1, 2, 11]),
        untracked: pick([0, 0, 0, 1, 4, 30]),
        conflicts: rare(pick([1, 2]), 14) || 0,
        stash: pick([0, 0, 0, 1, 2, 3, 6]),
        ahead: pick([0, 0, 0, 1, 4, 5, 9]),
        behind: pick([0, 0, 0, 0, 1, 3]),
        has_commits,
        on_default: rand() < 0.4,
        detached: rand() < 1 / 16,
        rewritten: rand() < 1 / 16,
        in_progress: rare(pick(["rebase", "merge", "cherry-pick", "revert", "bisect"]), 14),
        tests: rare(pick(["pass", "fail"]), 7),
        age: has_commits ? pick([0, 60, 3599, 3600, 7200, 86400, 259200, 700000, 1200000]) : null,
      };
      out.push({ signals: s, mood: window.repoPet.classify(s) });
    }
    return { title: document.title, value: out };
  });
  check(Array.isArray(verdicts) && verdicts.length === 618,
    "collected 618 page verdicts for the cross-check", `got ${verdicts && verdicts.length}`);
  const distinct = new Set(verdicts.map((v) => v.mood));
  check(distinct.size >= 18, "the sampled states reach a wide spread of moods",
    `${distinct.size} distinct: ${[...distinct].sort().join(",")}`);
  await writeFile(OUT, JSON.stringify(verdicts, null, 1));

  await context.close();

  // ---- narrow viewport, light preference ----------------------------------------
  context = await browser.newContext({
    viewport: { width: 390, height: 844 },
    colorScheme: "light",
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
  });
  page = await open(context);

  const narrow = await measure(page, () => {
    const de = document.documentElement;
    const overflowing = [];
    // Wide content is allowed to be wider than the screen as long as it scrolls inside
    // its own container. What is not allowed is content that pushes the page sideways,
    // so anything with a horizontally scrollable ancestor is exempt and everything else
    // has to fit.
    const scrollsInsideSomething = (el) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const ox = getComputedStyle(p).overflowX;
        if (ox === "auto" || ox === "scroll") return true;
      }
      return false;
    };
    document.querySelectorAll("body *").forEach((el) => {
      const r = el.getBoundingClientRect();
      if (r.right > de.clientWidth + 1 && !scrollsInsideSomething(el)) {
        overflowing.push(el.tagName.toLowerCase() + "." + (el.className || "") + " right=" + Math.round(r.right));
      }
    });
    return {
      title: document.title,
      value: {
        docScroll: de.scrollWidth,
        clientWidth: de.clientWidth,
        bodyScroll: document.body.scrollWidth,
        overflowing: overflowing.slice(0, 6),
      },
    };
  });
  check(narrow.docScroll <= narrow.clientWidth + 1, "no horizontal document scroll at 390px",
    `scrollWidth ${narrow.docScroll} vs clientWidth ${narrow.clientWidth}`);
  check(narrow.bodyScroll <= narrow.clientWidth + 1, "no horizontal body scroll at 390px",
    `body scrollWidth ${narrow.bodyScroll}`);
  check(narrow.overflowing.length === 0, "nothing pokes out past the viewport at 390px",
    narrow.overflowing.join(" | "));

  const lightBg = await measure(page, bodyBg);
  await measure(page, () => {
    document.documentElement.setAttribute("data-theme", "dark");
    return { title: document.title, value: null };
  });
  const forcedDarkOnLight = await measure(page, bodyBg);
  check(forcedDarkOnLight !== lightBg, 'data-theme="dark" overrides a light OS preference',
    `${lightBg} -> ${forcedDarkOnLight}`);

  // Contrast of body text against its ground, in both themes, at the narrow size.
  const contrast = await measure(page, () => {
    const lum = (css) => {
      const [r, g, b] = css.match(/[\d.]+/g).slice(0, 3).map(Number);
      const f = (c) => {
        c /= 255;
        return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
      };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const out = {};
    const ground = lum(getComputedStyle(document.body).backgroundColor);
    ["h1", ".lede", ".row .rule", ".row .name", "footer"].forEach((sel) => {
      const el = document.querySelector(sel);
      if (!el) return;
      const l = lum(getComputedStyle(el).color);
      const hi = Math.max(l, ground), lo = Math.min(l, ground);
      out[sel] = Number(((hi + 0.05) / (lo + 0.05)).toFixed(2));
    });
    return { title: document.title, value: out };
  });
  const worst = Math.min(...Object.values(contrast));
  check(worst >= 4.5, "body text clears 4.5:1 against the ground in the dark theme",
    JSON.stringify(contrast));

  await measure(page, () => {
    document.documentElement.setAttribute("data-theme", "light");
    return { title: document.title, value: null };
  });
  const contrastLight = await measure(page, () => {
    const lum = (css) => {
      const [r, g, b] = css.match(/[\d.]+/g).slice(0, 3).map(Number);
      const f = (c) => {
        c /= 255;
        return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
      };
      return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const ground = lum(getComputedStyle(document.body).backgroundColor);
    const out = {};
    ["h1", ".lede", ".row .rule", ".row .name", "footer"].forEach((sel) => {
      const el = document.querySelector(sel);
      if (!el) return;
      const l = lum(getComputedStyle(el).color);
      const hi = Math.max(l, ground), lo = Math.min(l, ground);
      out[sel] = Number(((hi + 0.05) / (lo + 0.05)).toFixed(2));
    });
    return { title: document.title, value: out };
  });
  const worstLight = Math.min(...Object.values(contrastLight));
  check(worstLight >= 4.5, "body text clears 4.5:1 against the ground in the light theme",
    JSON.stringify(contrastLight));

  // The presets have to be reachable and working on a touch viewport too.
  await page.click('.preset[data-preset="conflict"]');
  const narrowMood = await measure(page, petName);
  check(narrowMood === "conflicted", "presets work at 390px", `got ${narrowMood}`);

  await context.close();
} catch (err) {
  failures.push(`threw: ${err.message}`);
  notes.push(`  FAIL  ${err.stack}`);
} finally {
  await browser.close();
  server.close();
}

// ---- things collected across every page load -------------------------------------
const external = requested.filter((u) => !u.startsWith(base) && !u.startsWith("data:"));
check(external.length === 0, "the page loaded no external resources", external.join(", "));
check(pageErrors.length === 0, "no uncaught JavaScript errors", pageErrors.join(" | "));
check(consoleErrors.length === 0, "no console errors", consoleErrors.join(" | "));

console.log(notes.join("\n"));
if (failures.length) {
  console.error(`\nbrowser check FAILED, ${failures.length} problem(s):`);
  failures.forEach((f) => console.error(`  - ${f}`));
  process.exit(1);
}
console.log(`\nbrowser check passed, ${notes.filter((n) => n.includes("ok ")).length} assertions`);
