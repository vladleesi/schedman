// People who set larger text in their browser, or use only the keyboard.
const { test, expect, PASSWORD, signIn, healthy, inside } = require('./world.cjs');

test.describe('larger text', () => {
  test.skip(({ browserName }) => browserName !== 'chromium', 'Only Chrome can be started with another text size.');
  test('every screen follows the text size set in the browser, up to twice as large', async ({ playwright, site, channel }) => {
    const browser = await playwright.chromium.launch({ channel, args: ['--blink-settings=defaultFontSize=32'] });
    try {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await signIn(page, site);
      expect(await page.evaluate(() => parseFloat(getComputedStyle(document.body).fontSize))).toBeCloseTo(34, 0);
      for (const screen of ['/today', '/calendar', '/posts', '/write', '/accounts', '/settings', '/results']) {
        await page.goto(site.origin + screen);
        await expect(page.locator('main h1')).toBeVisible();
        await expect(page.locator('.ghost')).toHaveCount(0);
        await healthy(page, screen);
        await inside(page, screen, [1280, 640]);
      }
    } finally { await browser.close(); }
  });
});

test('signing in, moving around and answering a question works with the keyboard alone', async ({ page, site, browserName }) => {
  test.skip(browserName === 'webkit', 'Safari moves between links only with a setting of its own.');
  const focused = () => page.evaluate(() => { const one = document.activeElement; return (one.labels?.[0] || one).innerText.trim() || one.ariaLabel; });
  const reach = async (words) => {
    for (let step = 0; step < 60; step += 1) { if (words.test(await focused())) break; await page.keyboard.press('Tab'); }
    expect(await focused()).toMatch(words);
    // The mark that shows where you are must be there every time.
    expect(await page.evaluate(() => { const { outlineStyle, outlineWidth } = getComputedStyle(document.activeElement); return outlineStyle !== 'none' && parseFloat(outlineWidth) >= 2; })).toBe(true);
  };
  await page.goto(site.origin);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await reach(/^Email/);
  await page.keyboard.type('me@example.com');
  await reach(/^Password/);
  await page.keyboard.type(PASSWORD);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible();
  await reach(/^Settings$/);
  await page.keyboard.press('Enter');
  await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeVisible();
  await reach(/^Switch posting off$/);
  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  for (let step = 0; step < 6; step += 1) { await page.keyboard.press('Tab'); expect(await dialog.evaluate((one) => one.contains(document.activeElement) || document.activeElement === document.body)).toBe(true); }
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await reach(/^Switch posting off$/);
});
