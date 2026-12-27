#!/usr/bin/env node
// about-check.cjs (test branch only): opens the woowtechbot page in headless Chromium the way a person does, pairs
// this one browser with a code that vm-test.sh made (read from a file, never printed), opens About from the account
// menu, and prints the About dialog's text and links as JSON. vm-test.sh decides pass or fail from that text.
// Usage: node about-check.cjs BASE CODE_FILE SCREENSHOT LOCALE   (playwright from NODE_PATH)
"use strict";
const fs = require("node:fs");
const { chromium } = require("playwright");

const [base, codeFile, shot, locale = "en-US"] = process.argv.slice(2);
const log = (...a) => console.error("about-check:", ...a);

async function visibleNames(page) {
  return page.evaluate(() => [...document.querySelectorAll('button, [role="menuitem"], [role="button"], a')]
    .filter((e) => e.offsetParent !== null)
    .map((e) => (e.getAttribute("aria-label") || e.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60))
    .filter(Boolean).slice(0, 120));
}

async function clickFirst(page, locators, timeout = 4000) {
  for (const l of locators) {
    try {
      const el = l.first();
      await el.waitFor({ state: "visible", timeout });
      await el.click();
      return true;
    } catch { /* next */ }
  }
  return false;
}

async function openAbout(page) {
  const about = /^(About woowtechbot|關於 woowtechbot)$/;
  const help = /^(Help|說明)$/;
  const settings = /^(Settings|設定)$/;
  for (let attempt = 1; attempt <= 3; attempt++) {
    await page.keyboard.press("Escape").catch(() => {});
    // The account button at the foot of the sidebar opens the menu with Settings and Help.
    const opened = await page.evaluate(() => {
      const mark = document.querySelector("[data-sidebar-account]");
      const button = mark && mark.closest("button");
      if (!button) return false;
      button.click();
      return true;
    });
    log(`attempt ${attempt}: account menu ${opened ? "clicked" : "not found"}`);
    if (opened) {
      // Help's submenu, then About.
      if (await clickFirst(page, [page.getByRole("menuitem", { name: help }), page.getByText(help)])) {
        await page.waitForTimeout(400);
        if (await clickFirst(page, [page.getByRole("menuitem", { name: about }), page.getByText(about)])) return "account menu > Help > About";
      }
      await page.keyboard.press("Escape").catch(() => {});
      await page.evaluate(() => document.querySelector("[data-sidebar-account]")?.closest("button")?.click());
      // Settings, then About in its Help group.
      if (await clickFirst(page, [page.getByRole("menuitem", { name: settings }), page.getByText(settings)])) {
        await page.waitForTimeout(800);
        if (await clickFirst(page, [page.getByRole("button", { name: about }), page.getByText(about)], 8000)) return "account menu > Settings > About";
      }
    }
    await page.waitForTimeout(2000);
  }
  return null;
}

(async () => {
  const code = JSON.parse(fs.readFileSync(codeFile, "utf8")).code;
  fs.rmSync(codeFile, { force: true });
  const browser = await chromium.launch({ headless: true });
  const result = { base, locale, paired: false, opened_by: null, title: "", text: "", links: [], names: [] };
  try {
    const context = await browser.newContext({ locale, viewport: { width: 1360, height: 860 } });
    const page = await context.newPage();
    await page.goto(base, { waitUntil: "domcontentloaded", timeout: 60000 });
    const status = await page.evaluate(async (c) => {
      const r = await fetch("/api/auth/pair", { method: "POST", credentials: "same-origin",
        headers: { "content-type": "application/json" }, body: JSON.stringify({ code: c, cookie: true, label: "vm-test about" }) });
      return r.status;
    }, code);
    result.paired = status === 200;
    log(`pair redeem ${status}`);
    if (!result.paired) throw new Error(`pair redeem answered ${status}`);
    await page.goto(base, { waitUntil: "networkidle", timeout: 90000 }).catch(() => {});
    await page.waitForSelector("[data-sidebar-account]", { timeout: 90000 }).catch(() => log("no [data-sidebar-account] after 90 s"));
    result.opened_by = await openAbout(page);
    if (result.opened_by) {
      const dialog = page.locator('[role="dialog"][aria-labelledby="about-dialog-title"]').first();
      await dialog.waitFor({ state: "visible", timeout: 10000 });
      result.title = (await page.locator("#about-dialog-title").first().innerText()).trim();
      result.text = (await dialog.innerText()).replace(/\n+/g, "\n").trim();
      // The dialog's links as a person sees them (label and address), for the GitHub / OpenMausBot checks.
      result.links = await dialog.locator("a[href]").evaluateAll((as) => as.map((a) => ({
        text: (a.textContent || "").replace(/\s+/g, " ").trim(), href: a.getAttribute("href") || "" })));
    } else {
      result.names = await visibleNames(page);
    }
    await page.screenshot({ path: shot }).catch(() => {});
    // Unpair this browser again (vm-test.sh also cancels the pairing codes).
    await page.evaluate(() => fetch("/api/auth/logout", { method: "POST", credentials: "same-origin",
      headers: { "content-type": "application/json" }, body: "{}" }).then((r) => r.status)).catch(() => {});
  } catch (e) {
    result.error = String(e && e.message || e).slice(0, 400);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(result));
})();
