// Upper limits for what a first visit costs, on a phone-sized screen. Raise one only on purpose.
const { test, expect, signIn } = require('./world.cjs');

const KB = { script: 42, css: 10, font: 52, img: 8, other: 8 };
test.skip(({ browserName }) => browserName !== 'chromium', 'Only Chrome reports these measurements.');

for (const screen of ['/today', '/write', '/calendar']) {
  test(`${screen} stays light, quick and still`, async ({ page: first, site, browser, context }) => {
    await signIn(first, site);
    // Another window with the same sign-in and nothing stored yet.
    const fresh = await browser.newContext({ storageState: await context.storageState(), viewport: { width: 390, height: 844 } }), page = await fresh.newPage();
    await page.addInitScript(() => {
      window.seen = { moved: 0, shown: 0 };
      new PerformanceObserver((list) => { for (const one of list.getEntries()) if (!one.hadRecentInput) window.seen.moved += one.value; }).observe({ type: 'layout-shift', buffered: true });
      new PerformanceObserver((list) => { window.seen.shown = list.getEntries().at(-1).startTime; }).observe({ type: 'largest-contentful-paint', buffered: true });
    });
    await page.goto(site.origin + screen, { waitUntil: 'networkidle' });
    await expect(page.locator('main h1')).toBeVisible();
    const found = await page.evaluate(() => {
      const sizes = { script: 0, css: 0, font: 0, img: 0, other: 0 }, all = performance.getEntriesByType('resource');
      for (const { name, transferSize } of all) sizes[/\.js$/.test(name) ? 'script' : /\.css$/.test(name) ? 'css' : /\.woff2$/.test(name) ? 'font' : /\.svg$/.test(name) ? 'img' : 'other'] += transferSize / 1024;
      return { sizes, count: all.length, long: performance.getEntriesByType('navigation')[0].transferSize / 1024, ...window.seen };
    });
    test.info().annotations.push({ type: 'measured', description: JSON.stringify(found) });
    if (process.env.SHOW) console.log(screen, JSON.stringify(found));
    for (const [kind, most] of Object.entries(KB)) { expect(found.sizes[kind], `${kind}, in KB`).toBeGreaterThan(0); expect(found.sizes[kind], `${kind}, in KB`).toBeLessThan(most); }
    expect(found.count, 'requests').toBeLessThan(25);
    expect(found.moved, 'layout shift').toBeLessThan(0.1);
    expect(found.shown, 'main content, in ms').toBeGreaterThan(0);
    expect(found.shown, 'main content, in ms').toBeLessThan(2500);
    await fresh.close();
  });
}
