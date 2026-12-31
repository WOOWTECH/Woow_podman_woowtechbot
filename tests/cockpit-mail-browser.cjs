'use strict';
// Real Chromium against the page and a Cockpit protocol double; no live service. The card holds the first
// administrator email only: the sign-in mail relay URL and token fields went in 0.1.14-1.
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright-core');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'cockpit/page/index.html'), 'utf8')
  .replace(/<script[^>]*><\/script>/g, '');
const script = fs.readFileSync(path.join(root, 'cockpit/page/bot.js'), 'utf8');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE, headless: true, args: ['--no-sandbox'] });
  try {
    const page = await browser.newPage();
    await page.setContent(html);
    await page.evaluate(() => {
      window.requests = [];
      window.cockpit = {
        hidden: false, addEventListener() {}, jump() {}, permission: () => ({ allowed: true, addEventListener() {} }),
        spawn(argv) {
          const request = { argv, input: null }; window.requests.push(request);
          return {
            input(value, stream) { request.input = value; request.inputClosed = !stream; }, stream() {}, close() {},
            then(resolve) {
              const command = argv[1];
              const result = command === 'mail-read' ? { firstAdminEmail: 'old@example.test' }
                : command === 'mail-save' ? { saved: true }
                  : { owner: 'fixture', podman: '4.9', container: { status: 'running' }, unit: {},
                    app: { now: Date.now(), publicUrl: '', publishedUrl: '', engines: [], pending: [], devices: [] } };
              setTimeout(() => resolve(JSON.stringify(result)), 0);
            },
          };
        },
      };
    });
    await page.addScriptTag({ content: script });
    await page.locator('#mail-load').click();
    await page.locator('#mail-form').waitFor({ state: 'visible' });
    if (await page.locator('#mail-admin').inputValue() !== 'old@example.test') throw Error('saved email not shown');
    for (const gone of ['#mail-url', '#mail-token', '#mail-token-help', '#fact-mail']) {
      if (await page.locator(gone).count()) throw Error(`${gone} is still on the page`);
    }
    await page.locator('#mail-admin').fill('admin@example.test');
    await page.locator('#mail-save').click();
    await page.getByText('設定已儲存，服務尚未重啟。', { exact: false }).waitFor();
    const requests = await page.evaluate(() => window.requests);
    const request = requests.find(item => item.argv[1] === 'mail-save');
    if (!request || request.argv.join(' ').includes('admin@example.test')) throw Error('value in argv or save missing');
    if (!request.inputClosed) throw Error('Cockpit input stream left open');
    if (request.input !== JSON.stringify({ firstAdminEmail: 'admin@example.test' })) throw Error(`form input: ${request.input}`);
    console.log('Chromium: read the first administrator email, no relay fields, submit over stdin: PASS');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
