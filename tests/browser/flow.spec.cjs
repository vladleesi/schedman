// Drives the real app in practice mode through everything an owner does.
const { execFileSync } = require('node:child_process');
const { test, expect, python, PASSWORD, signIn, press, saved, go, healthy, inside } = require('./world.cjs');

const png = (width, height) => execFileSync(python, ['-c', `import sys; from PIL import Image; import random; random.seed(1); Image.effect_noise((${width}, ${height}), 90).convert("RGB").save(sys.stdout.buffer, "PNG")`], { maxBuffer: 1 << 26 });

const WIDTHS = [320, 360, 480, 600, 768, 900, 960, 1040, 1180, 1300, 1700];

test.describe('from nothing', () => {
  test.use({ seeded: false });
  test('sets up, links, writes, schedules, undoes and schedules again', async ({ page, site }) => {
    await page.goto(site.origin);
    await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible();
    await healthy(page, 'setup');
    await inside(page, 'setup', WIDTHS);
    await page.getByLabel('Setup code').fill('WRONG');
    await page.getByLabel('Email').fill('me@example.com');
    await page.getByLabel(/^Password/).fill(PASSWORD);
    await press(page, 'Create my account');
    await expect(page.getByLabel('Setup code')).toHaveAttribute('aria-invalid', 'true');
    await page.getByLabel('Setup code').fill(/Setup code: (\S+)/.exec(site.log())[1]);
    await press(page, 'Create my account');
    await expect(page).toHaveURL(/welcome/);
    await healthy(page, 'welcome');

    await page.goto(site.origin + '/link?network=bluesky');
    await press(page, 'Check it');
    await expect(page.getByLabel('A made-up name')).toBeFocused();
    await page.getByLabel('A made-up name').fill('sam.example');
    await press(page, 'Check it');
    await expect(page.getByRole('heading', { name: 'Is this your account?' })).toBeVisible();
    await healthy(page, 'confirm');
    await page.getByRole('button', { name: /^Link @sam\.example/ }).click();
    await expect(page.getByRole('heading', { name: '@sam.example is linked' })).toBeVisible();
    await page.getByRole('link', { name: 'Write a post' }).click();

    await page.getByLabel('Your text').fill('Hello from a test. <img src=x onerror=alert(1)>');
    await saved(page);
    await expect(page).toHaveURL(/write\?id=/);
    await expect(page.locator('.look')).toContainText('<img src=x onerror=alert(1)>');
    await page.locator('input[type=file]').setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: png(900, 600) });
    await page.getByLabel(/What’s in the picture/).fill('Grey noise');
    await expect(page.locator('.look img[alt="Grey noise"]')).toBeVisible();
    await expect(go(page)).toHaveText('Schedule on 1 network');
    await go(page).click();
    await expect(page.getByRole('heading', { name: 'All set!' })).toBeVisible();
    await healthy(page, 'done');
    await press(page, 'Undo');
    await expect(page.getByLabel('Your text')).toHaveValue(/Hello from a test/);
    await page.getByLabel('Your text').fill('Hello again.');
    await go(page).click();
    await expect(page.getByRole('heading', { name: 'All set!' })).toBeVisible();
    await page.goto(site.origin + '/posts?tab=coming');
    await expect(page.locator('tbody tr')).toHaveCount(1);
    await expect(page.locator('tbody')).toContainText('Hello again');
  });
});

const SCREENS = ['/today', '/updates', '/calendar', '/posts', '/posts?tab=trouble', '/results', '/drafts', '/write', '/accounts', '/link', '/settings', '/x-prices', '/nothing-here'];
for (const [name, options] of Object.entries({ 'wide and light': { width: 1440, scheme: 'light' }, 'phone and dark': { width: 390, scheme: 'dark' }, 'narrow and light': { width: 320, scheme: 'light' } })) {
  test.describe(name, () => {
    test.use({ colorScheme: options.scheme, viewport: { width: options.width, height: 900 }, reducedMotion: 'reduce' });
    test(`every screen fits and has no known accessibility problem, ${name}`, async ({ page, site }) => {
      await page.goto(site.origin);
      await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
      await healthy(page, 'sign in');
      await signIn(page, site);
      for (const screen of SCREENS) {
        await page.goto(site.origin + screen);
        await expect(page.locator('main h1')).toBeVisible();
        await expect(page.locator('.ghost')).toHaveCount(0);
        await healthy(page, screen);
      }
      await page.goto(site.origin + '/today');
      await press(page, 'Timeline');
      await expect(page.getByRole('region', { name: 'Timeline, scrolls sideways' })).toBeVisible();
      await healthy(page, 'timeline');
      await page.goto(site.origin + '/calendar');
      for (const view of ['Week', 'Month', 'List']) { await press(page, view); await healthy(page, `calendar ${view}`); }
    });
  });
}

test('one text per network, a time per network, and problems that say what to do', async ({ page, site }) => {
  await signIn(page, site, '/write');
  await page.getByLabel('Your text').fill('a'.repeat(290));
  await expect(page.getByText('Too long by 10 characters').first()).toBeVisible();
  await expect(go(page)).toHaveText('Schedule on 2 networks');
  await go(page).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Schedule without X?');
  await healthy(page, 'question');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(go(page)).toBeFocused();
  await press(page, 'Shorten it for X');
  await page.getByLabel('Text for X only').fill('Short for X https://example.com');
  await expect(page.getByText('On X this post costs $0.20')).toBeVisible();
  await press(page, 'Back to the text for all networks');
  await expect(page.getByLabel('Your text')).toHaveValue('a'.repeat(290));
  await press(page, 'A time for each network');
  const day = await page.evaluate(() => new Date(Date.now() + 3 * 86400e3).toISOString().slice(0, 10));
  await page.getByLabel('X, day').fill(day);
  await page.getByLabel('X, time').fill('10:15');
  await healthy(page, 'time for each');
  await press(page, 'See all of them together');
  await page.getByLabel('Show in dark mode').check();
  await healthy(page, 'all previews');
  await press(page, 'Back to writing');
  await expect(go(page)).toHaveText('Schedule on 3 networks');
  await go(page).click();
  await expect(page.getByRole('heading', { name: 'All set!' })).toBeVisible();
  await page.goto(site.origin + '/posts?tab=coming&network=x');
  await expect(page.locator('tbody')).toContainText('10:15');
});

test('an answer that was cut off is not taken for an empty one, and leaving a page is not a problem', async ({ page, site }) => {
  await signIn(page, site, '/write');
  // Browsers say AbortError when the reader leaves the page, and something else when the connection breaks.
  for (const [name, complaints] of [['NetworkError', 1], ['AbortError', 0]]) {
    await page.goto(site.origin + '/write');
    await page.getByLabel('Your text').fill(`Cut off by ${name}`);
    await saved(page);
    await page.evaluate((reason) => {
      const real = window.fetch;
      window.fetch = (address, options) => {
        if (address !== '/api/me') return real(address, options);
        window.fetch = real;
        window.cut = true;
        return Promise.resolve(Object.assign(new Response(), { json: () => Promise.reject(new DOMException('Cut off', reason)) }));
      };
    }, name);
    await go(page).click();
    await expect(page.getByRole('heading', { name: 'All set!' })).toBeVisible();
    await page.waitForFunction(() => window.cut);
    await expect(page.getByText('We couldn’t reach Schedmen')).toHaveCount(complaints);
    await expect(page.getByText('Something went wrong')).toHaveCount(0);
  }
});

test('posts right now after a question, and the result arrives by itself', async ({ page, site }) => {
  await signIn(page, site, '/write');
  await page.getByLabel('Your text').fill('Right now, please');
  await page.getByRole('radio', { name: 'Right now' }).check();
  await go(page).click();
  await expect(page.getByRole('dialog')).toContainText('Post it right now?');
  await press(page.getByRole('dialog'), 'Post to 3 networks');
  await expect(page.getByRole('heading', { name: 'Good practice!' })).toBeVisible();
  await page.getByRole('link', { name: 'See my posts' }).click();
  const card = page.locator('article', { hasText: 'Right now, please' });
  await expect(card.getByText(/^Practiced\. Nothing went to/)).toHaveCount(3, { timeout: 30000 });
  // Practice must never look like a real post, on any screen.
  for (const screen of ['/today', '/posts?tab=posted', '/calendar', '/results', '/updates']) {
    await page.goto(site.origin + screen);
    await expect(page.locator('main h1')).toBeVisible();
    await expect(page.locator('.ghost')).toHaveCount(0);
    if (screen === '/posts?tab=posted') { await page.locator('tbody tr', { hasText: 'Right now, please' }).first().getByRole('button').click(); await expect(page.getByText('This was only practice')).toBeVisible(); await page.getByText('What happened, step by step').click(); }
    expect(await page.locator('main').innerText(), screen).not.toMatch(/\bPosted\b|posts? went out|is up on|On (X|Bluesky|Threads|LinkedIn) since|confirmed it|We sent it/);
  }
});

test('text survives a lost connection, and two editors never overwrite each other', async ({ page, site, context }) => {
  await signIn(page, site, '/write');
  await page.getByLabel('Your text').fill('First version');
  await saved(page);
  await context.setOffline(true);
  await page.getByLabel('Your text').fill('Written while offline');
  await expect(page.getByText('Not saved yet.')).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText('Not saved yet.')).toHaveCount(0);
  await saved(page);
  const other = await context.newPage();
  await other.goto(page.url());
  await expect(other.getByLabel('Your text')).toHaveValue('Written while offline');
  await other.getByLabel('Your text').fill('Changed in the other window');
  await saved(other);
  await page.getByLabel('Your text').fill('Changed in this window');
  await expect(page.getByText('You changed this somewhere else too.')).toBeVisible();
  await page.getByRole('link', { name: 'Compare them' }).click();
  await expect(page.getByText('Changed in the other window').first()).toBeVisible();
  await expect(page.getByText('Changed in this window').first()).toBeVisible();
  await press(page, 'Keep both');
  await expect(page.getByRole('button', { name: 'Keep both' })).toHaveCount(0);
});

test('signing in again lets the owner decide about each waiting post', async ({ page, site }) => {
  await signIn(page, site);
  await page.getByRole('link', { name: /^Sign in to Threads/ }).click();
  await page.locator(`[data-key="sign-${site.accounts.threads}"]`).click();
  await page.getByLabel('A made-up name').fill('somebody.else');
  await press(page, 'Check it');
  await expect(page.getByRole('heading', { name: 'That’s another account' })).toBeVisible();
  await press(page, 'Sign in as @sam');
  await page.getByLabel('A made-up name').fill('sam');
  await press(page, 'Check it');
  await press(page, 'Link @sam');
  await expect(page.getByRole('heading', { name: 'You’re signed in!' })).toBeVisible();
  await healthy(page, 'release');
  await press(page, 'Save for 2 posts');
  await expect(page.getByText('Choose what happens to each post first.')).toBeVisible();
  await page.getByLabel('What happens to Price alerts are live').selectOption('skip');
  await press(page, 'Save for 2 posts');
  await expect(page.getByRole('heading', { name: 'You’re signed in!' })).toHaveCount(0);
});

test('checking, trying again, cancelling and moving a post', async ({ page, site }) => {
  await signIn(page, site, '/posts?tab=trouble');
  await page.locator('tbody tr', { hasText: 'Please check' }).getByRole('button').click();
  await healthy(page, 'post to check');
  await expect(page.getByRole('heading', { name: 'Did this post go out?' })).toBeVisible();
  await press(page, 'No, it isn’t');
  await expect(page.getByText('people will see it twice')).toBeVisible();
  await press(page, 'Go back');
  await press(page, 'Yes, it’s there');
  await expect(page.getByText('Good. Marked as posted')).toBeVisible();
  await expect(page.locator('tbody tr', { hasText: 'Please check' })).toHaveCount(0);
  await page.goto(site.origin + '/posts?tab=coming');
  await expect(page.getByRole('button', { name: 'Pause', exact: true })).toBeVisible();
  const rows = await page.locator('tbody tr').count();
  expect(rows).toBeGreaterThan(1);
  await press(page, 'Pause');
  await expect(page.locator('tbody tr')).toHaveCount(rows - 1);
  await press(page, 'Cancel it');
  await press(page.getByRole('dialog'), 'Keep it');
  await expect(page.locator('tbody tr')).toHaveCount(rows - 1);
  await press(page, 'Cancel it');
  await press(page.getByRole('dialog'), 'Yes, cancel it');
  await expect(page.locator('#chosen')).toHaveText('Cancelled');
  await page.goto(site.origin + '/calendar');
  await press(page, 'List');
  await page.getByRole('button', { name: /^Move/ }).last().click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await healthy(page, 'move');
  await page.getByRole('dialog').getByLabel('Time').fill('11:45');
  await page.getByRole('dialog').getByLabel('Day').fill(await page.evaluate(() => new Date(Date.now() + 2 * 86400e3).toISOString().slice(0, 10)));
  await press(page.getByRole('dialog'), 'Move it');
  await expect(page.getByText('Moved', { exact: true })).toBeVisible();
});

test('settings: limit, network codes, password, copy and other devices', async ({ page, site }) => {
  await signIn(page, site, '/x-prices');
  await page.getByRole('link', { name: 'Change my limit' }).click();
  await expect(page.getByLabel('Limit per month, US$')).toBeFocused();
  await page.getByLabel('Limit per month, US$').fill('zero');
  await press(page, 'Save limit');
  await expect(page.getByText('Type an amount above zero, for example 10.')).toBeVisible();
  await page.getByLabel('Limit per month, US$').fill('25');
  await press(page, 'Save limit');
  await expect(page.getByText('of $25 used in')).toBeVisible();
  await press(page, 'Set up X');
  await healthy(page, 'codes');
  await page.getByLabel('Client ID').fill('my-client');
  await page.getByLabel('Client Secret').fill('not-a-real-secret');
  await press(page, 'Save codes');
  await expect(page.getByRole('button', { name: 'Change codes for X' })).toBeVisible();
  expect(await (await page.request.get(site.origin + '/api/settings')).text()).not.toContain('not-a-real-secret');
  await press(page, 'Change password');
  await page.getByLabel('Current password').fill('wrong');
  await page.getByLabel('New password').fill('four other random words');
  await press(page, 'Save password');
  await expect(page.getByLabel('Current password')).toHaveAttribute('aria-invalid', 'true');
  await page.getByLabel('Current password').fill(PASSWORD);
  await press(page, 'Save password');
  await expect(page.getByText('Your password is changed.')).toBeVisible();
  await press(page, 'Get a copy');
  await expect(page.getByRole('link', { name: 'Download' })).toBeVisible({ timeout: 30000 });
  await press(page, 'Sign out');
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
});

test('a planned post can be changed until it leaves, and unsaved changes can be thrown away', async ({ page, site }) => {
  await signIn(page, site, '/calendar');
  await press(page, 'List');
  await page.goto(site.origin + '/posts?tab=coming');
  await page.locator('tbody').getByRole('button', { name: 'Your year in games' }).click();
  await page.getByRole('link', { name: 'Edit', exact: true }).click();
  await expect(page.getByText('You’re editing a planned post.')).toBeVisible();
  await expect(page.getByLabel(/^Text for X only/)).toBeVisible();
  await page.getByLabel(/^Text for X only/).fill('A better text');
  await press(page, 'Throw away changes');
  await press(page.getByRole('dialog'), 'Throw them away');
  await expect(page.getByLabel(/^Text for X only/)).toHaveValue(/Your year in games/);
  await page.getByLabel(/^Text for X only/).fill('A better text');
  await expect(go(page)).toHaveText('Save changes');
  await go(page).click();
  await expect(page.getByRole('heading', { name: 'Changes saved!' })).toBeVisible();
  await page.goto(site.origin + '/posts?tab=coming');
  await page.locator('tbody').getByRole('button', { name: 'Your year in games' }).click();
  await expect(page.locator('.look')).toContainText('A better text');
});

test('every way back from a network says what happened', async ({ page, site }) => {
  await signIn(page, site);
  for (const [kind, title] of Object.entries({ no: 'Nothing was linked', scope: 'Threads needs one more yes', late: 'That took a while', codes: 'Threads doesn’t accept your codes', down: 'Threads isn’t working right now', setup: 'Threads isn’t set up yet' })) {
    await page.goto(`${site.origin}/link?problem=${kind}&network=threads`);
    await expect(page.getByRole('heading', { name: title })).toBeVisible();
    await healthy(page, kind);
  }
  await page.goto(site.origin + '/link?pending=not-a-ticket');
  await expect(page.getByRole('heading', { name: 'That took a while' })).toBeVisible();
});

test('nothing sticks out of its place at any width', async ({ page, site }) => {
  await page.goto(site.origin);
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await inside(page, 'sign in', WIDTHS);
  await signIn(page, site);
  for (const screen of SCREENS) {
    await page.goto(site.origin + screen);
    await expect(page.locator('main h1')).toBeVisible();
    await expect(page.locator('.ghost')).toHaveCount(0);
    // The test posts are usually from today, and other days need more room.
    await page.evaluate(() => { for (const day of document.querySelectorAll('.queue td:first-child .soft')) day.textContent = 'Wed, Dec 30'; });
    await inside(page, screen, WIDTHS);
  }
});

test('a time that happens twice or never asks instead of guessing', async ({ page, site }) => {
  await signIn(page, site, '/write');
  await page.getByLabel('Your text').fill('Clock change');
  await page.getByRole('radio', { name: 'Pick a day and time' }).check();
  await page.getByText('More options').click();
  await page.getByLabel('Time zone').selectOption('America/New_York');
  await page.getByLabel('When, day').fill('2027-03-14');
  await page.getByLabel('When, time').fill('02:30');
  await expect(page.getByText('There is no 02:30 that night.')).toBeVisible();
  await expect(go(page)).toHaveText('Not ready yet');
  await press(page, 'Use 03:30');
  await expect(page.getByText('There is no 02:30 that night.')).toHaveCount(0);
  await page.getByLabel('When, day').fill('2027-11-07');
  await page.getByLabel('When, time').fill('01:30');
  await expect(page.getByText('There are two 01:30s that night.')).toBeVisible();
  await press(page, 'Choose');
  await page.getByRole('radio', { name: /^The second 01:30/ }).check();
  await healthy(page, 'twice');
  await press(page, 'Use this time');
  await expect(go(page)).toHaveText('Schedule on 3 networks');
});
