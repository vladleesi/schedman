// The real app in practice mode. Every test starts its own server with its own empty data folder.
const { test: base, expect } = require('@playwright/test');
const { spawn, execFileSync } = require('node:child_process');
const fs = require('node:fs'), net = require('node:net'), os = require('node:os'), path = require('node:path');
const axe = fs.readFileSync(require.resolve('axe-core/axe.min.js'), 'utf8');

const root = path.resolve(__dirname, '../..');
const python = process.env.PYTHON || path.join(root, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
const PASSWORD = 'three random words';
const freePort = () => new Promise((resolve) => { const server = net.createServer().listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => resolve(port)); }); });

const test = base.extend({
  seeded: [true, { option: true }],
  site: async ({ seeded, page }, use) => {
    const folder = fs.mkdtempSync(path.join(os.tmpdir(), 'schedmen-test-')), port = await freePort(), origin = `http://127.0.0.1:${port}`;
    const made = seeded ? JSON.parse(execFileSync(python, ['tests/browser/seed.py', folder, String(port)], { cwd: root, encoding: 'utf8' })) : {};
    const env = { ...process.env, SCHEDMEN_DATA: folder, SCHEDMEN_PORT: String(port), SCHEDMEN_PRACTICE: '1', PYTHONUTF8: '1', PYTHONUNBUFFERED: '1' };
    const server = spawn(python, ['-m', 'schedmen', 'serve'], { cwd: root, env });
    let log = '';
    server.stdout.on('data', (data) => { log += data; });
    server.stderr.on('data', (data) => { log += data; });
    await expect.poll(() => log, { timeout: 20000 }).toContain('is on at');
    const problems = [];
    page.on('pageerror', (error) => problems.push(error.message));
    page.on('console', (message) => { if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) problems.push(message.text()); });
    page.on('response', (response) => { if (response.status() >= 500) problems.push(`${response.status()} ${response.url()}`); });
    await use({ ...made, origin, log: () => log, problems });
    const gone = new Promise((resolve) => server.once('exit', resolve));
    server.kill();
    await gone;
    // On Windows the virtual environment's python.exe only starts the real one, which ends a moment later and then lets go of its files.
    await expect(async () => fs.rmSync(folder, { recursive: true, force: true })).toPass({ timeout: 10000 });
    expect(problems).toEqual([]);
    expect(log).not.toContain('Traceback');
  },
});

async function signIn(page, site, to = '/') {
  await page.goto(site.origin + to);
  await page.getByLabel('Email').fill('me@example.com');
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
  // Leaving while the first page still loads its code cancels that, and Safari's engine reports it as an error.
  await expect(page.locator('main h1')).toBeVisible();
}
const press = (scope, name) => scope.getByRole('button', { name, exact: true }).click();
const saved = (page) => expect(page.getByText(/^Saved at/)).toBeVisible();
const go = (page) => page.locator('[data-key=go]');
// Both look at everything before the test fails, so one run shows every problem.
async function healthy(page, where) {
  await page.evaluate(() => document.fonts.ready);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect.soft(wide, `${where} scrolls sideways`).toBeLessThanOrEqual(0);
  // A damaged picture raises no error anywhere, so ask each one whether it has something to show.
  const blank = await page.evaluate(() => Promise.all([...document.images].map((one) => one.decode().then(() => '', () => one.src))));
  expect.soft(blank.filter(Boolean), `pictures in ${where}`).toEqual([]);
  const found = await page.evaluate(`${axe};axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'] }).then((all) => all.violations.map((one) => one.id + ': ' + one.nodes.slice(0, 3).map((node) => node.target + ' ' + (node.any[0]?.message || '')).join(' | ')))`);
  expect.soft(found, where).toEqual([]);
}
// Text can stick out over its neighbour without making the page scroll. Tabs and tables reach 8 px out on purpose.
async function inside(page, where, widths) {
  await page.evaluate(() => { for (const one of document.querySelectorAll('details')) one.open = true; return document.fonts.ready; });
  for (const width of widths) {
    await page.setViewportSize({ width, height: 900 });
    const found = await page.evaluate(() => [...document.querySelectorAll('body *')].filter((one) => one.clientWidth && !one.closest('svg') && one.checkVisibility()
      && getComputedStyle(one).overflowX === 'visible' && one.scrollWidth - one.clientWidth > 9).map((one) => `${one.tagName}.${one.className} +${one.scrollWidth - one.clientWidth}`));
    expect.soft(found, `${where} at ${width}`).toEqual([]);
  }
}

module.exports = { test, expect, python, PASSWORD, signIn, press, saved, go, healthy, inside };
