'use strict';
// Real Chromium against the page and a Cockpit protocol double; no live service or mail.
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
              const result = command === 'mail-read' ? { firstAdminEmail: '', relayUrl: 'https://mail.example/api/woowtechbot/signin-mail', tokenConfigured: true }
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
    if (!await page.locator('#mail-token-help').textContent().then(s => s.includes('保留'))) throw Error('existing token state missing');
    await page.locator('#mail-admin').fill('admin@example.test');
    await page.locator('#mail-token').fill('fixture-secret');
    await page.locator('#mail-save').click();
    await page.getByText('設定已儲存，服務尚未重啟。', { exact: false }).waitFor();
    if (await page.locator('#mail-token').inputValue()) throw Error('token remains in the form');
    const requests = await page.evaluate(() => window.requests);
    const request = requests.find(item => item.argv[1] === 'mail-save');
    if (!request || request.argv.join(' ').includes('fixture-secret')) throw Error('secret in argv or save missing');
    if (!request.inputClosed) throw Error('Cockpit input stream left open');
    const saved = JSON.parse(request.input);
    if (saved.firstAdminEmail !== 'admin@example.test' || saved.token !== 'fixture-secret') throw Error('form input not sent');
    console.log('Chromium: read form, preserve token state, submit over stdin and clear input: PASS');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
