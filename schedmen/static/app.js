// Starts the page: who is signed in, which screen is open, and whether anything changed on the server.
import { get, post, onSignedOut } from './api.js';
import { h, art, icon, link, button, textButton, toasts, toast, complain, cancelled, show, waiting, empty } from './ui.js';
import { rehearsal, plural } from './words.js';
import { dayName, wall, span } from './time.js';

const ROUTES = {
  '': ['./today.js', 'Today'], today: ['./today.js', 'Today'], updates: ['./updates.js', 'Updates'], calendar: ['./calendar.js', 'Calendar'], posts: ['./posts.js', 'All posts'],
  results: ['./results.js', 'Results'], drafts: ['./drafts.js', 'Drafts'], write: ['./write.js', 'New post'], accounts: ['./accounts.js', 'Accounts'], link: ['./link.js', 'Link an account'],
  settings: ['./settings.js', 'Settings'], 'x-prices': ['./prices.js', 'What X charges'], welcome: ['./welcome.js', 'Link your first account'],
};
const NAV = [['today', 'Today', 'M4 11l8-7l8 7v9h-5v-6H9v6H4z'], ['calendar', 'Calendar', 'M4 6h16v14H4zM4 11h16M8 3v5M16 3v5'], ['posts', 'All posts', 'M8 6h12M8 12h12M8 18h12M4 6h.1M4 12h.1M4 18h.1'],
  ['drafts', 'Drafts', 'M5 19l1-5L16 4l4 4L10 18zM13 7l4 4'], ['accounts', 'Accounts', 'M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v3'], ['settings', 'Settings', 'M4 7h9M19 7h1M4 17h1M11 17h9M16 4.5v5M8 14.5v5']];
const PARENT = { '': 'today', updates: 'today', results: 'posts', link: 'accounts', welcome: 'accounts', 'x-prices': 'settings' };

const root = document.getElementById('app');
const main = h('main', { id: 'main', tabindex: -1 }), content = h('div', {}), banners = h('div', {});
main.append(banners, content);
let page = null, turn = 0, version = 0, door = false, down = false, failures = 0, pulseTimer, shell = null;

export const app = {
  me: null,
  get profile() {
    const open = this.me.profiles.filter((item) => !item.hidden);
    return open.find((item) => item.id === localStorage.getItem('profile')) || open[0];
  },
  get accounts() { return this.me.accounts.filter((item) => item.profile === this.profile.id); },
  get linked() { return this.accounts.filter((item) => item.health !== 'unlinked'); },
  get zone() { return this.profile.zone; },
  setProfile(id) { localStorage.setItem('profile', id); frame(); page?.profile ? page.profile() : open(); },
  go(path, { replace = false } = {}) { history[replace ? 'replaceState' : 'pushState'](null, '', path); return open(); },
  async reload() { await refreshMe(); },
};

async function refreshMe() {
  app.me = await get('me');
  rehearsal.on = app.me.practice;
  version = app.me.version;
  if (Math.abs(app.me.now - Date.now() / 1000) > 60) app.me.alerts.push({ kind: 'device' });
  frame();
}

const where = () => location.pathname.split('/')[1];

function frame() {
  if (door) return;
  const now = PARENT[where()] ?? where();
  const open = app.me.profiles.filter((item) => !item.hidden);
  const side = h('header', { class: 'side' },
    link('/', [art('logo'), h('span', { class: 'word' }, 'Schedmen')], { class: 'brand', 'aria-label': 'Schedmen, go to Today' }),
    h('label', {}, h('span', {}, 'Posting as'), h('select', { 'data-key': 'profile', value: app.profile.id, onchange: (event) => app.setProfile(event.target.value) },
      open.map((item) => h('option', { value: item.id }, item.name)))),
    link('/write', 'Create post', { class: 'make' }),
    h('nav', { 'aria-label': 'Main' }, NAV.map(([key, words, path]) => h('a', { href: '/' + key, 'data-key': 'nav-' + key, 'aria-current': key === now ? 'page' : null }, icon(path), words))),
    h('div', { class: 'peek', 'aria-hidden': true }, art('peek')));
  if (!shell) { shell = h('div', { class: 'shell' }); show(root, h('a', { class: 'skip', href: '#main' }, 'Skip to main content'), shell, toasts); shell.append(side, main); }
  else {
    const key = shell.firstChild.contains(document.activeElement) && document.activeElement.dataset.key;
    shell.firstChild.replaceWith(side);
    if (key) side.querySelector(`[data-key="${key}"]`)?.focus();
  }
  drawBanners();
}

const banner = (tone, title, words, ...actions) => h('div', { class: `banner ${tone}`, role: 'status' }, h('div', {}, h('strong', {}, title), words && [' ', words]), actions);
let shown = '';
function drawBanners() {
  const offline = !navigator.onLine, state = JSON.stringify([offline, down, app.me.alerts, app.me.practice]);
  if (state === shown) return;
  shown = state;
  const switchOn = () => button('Switch posting on', async () => { await post('posting', { on: true }); toast('Posting is on'); await refreshMe(); }, { class: 'slim' });
  const kinds = {
    second: () => banner('', 'Another Schedmen is running.', 'Only one can post and save. This one is waiting, so nothing goes out twice. Stop the other one to use this one.'),
    off: (alert) => banner('', 'Posting is switched off.', alert.restored ? `This is a backup from ${dayName(wall(alert.restored, app.zone).slice(0, 10), { month: 'long', day: 'numeric' })}. Check which posts already went out, then switch it on.` : 'Nothing goes out until you switch it on.',
      alert.restored && link('/posts?tab=trouble', 'Check the posts', { class: 'button slim' }), switchOn()),
    clock: (alert) => banner('coral', alert.seconds ? `This computer’s clock is ${span(Math.abs(alert.seconds))} ${alert.seconds < 0 ? 'slow' : 'fast'}.` : 'We can’t check this computer’s clock.', `${alert.stopped ? 'Posting waits until it’s right.' : 'Posts could go out at the wrong time.'} Switch on automatic time on the computer Schedmen runs on.`),
    backup: (alert) => banner('coral', alert.last ? `No backup for ${Math.floor((Date.now() / 1000 - alert.last) / 86400)} days.` : 'No backup worked yet.', alert.why, link('/settings', 'Open settings', { class: 'button slim' })),
    space: (alert) => banner('', 'Space is running out.', `New videos may not upload.${alert.unused ? ` ${plural(alert.unused, 'old file')} ${alert.unused === 1 ? 'isn’t' : 'aren’t'} used by any post.` : ''}`,
      alert.unused > 0 && button(`Delete ${plural(alert.unused, 'old file')}`, async () => { const done = await post('media/sweep'); toast(`${plural(done.deleted, 'file')} deleted`); await refreshMe(); }, { class: 'slim' })),
    device: () => banner('', 'This device’s clock is wrong.', 'Times like “in 5 minutes” may be off here. Your posts aren’t affected.'),
  };
  banners.replaceChildren(...[
    offline && banner('', 'You’re offline.', 'Scheduled posts still go out if Schedmen runs somewhere else. You can keep writing.'),
    !offline && down && banner('coral', 'Schedmen doesn’t answer.', 'It may be switched off. If it is, posts won’t go out until it’s back.', button('Try again', pulse, { class: 'slim' })),
    app.me.practice && banner('lav', 'This is practice mode.', 'Nothing is sent to any network, and every account here is made up. To post for real, start Schedmen without practice mode.'),
    ...app.me.alerts.map((alert) => kinds[alert.kind]?.(alert)),
  ].filter(Boolean));
}

export async function open({ keep = false } = {}) {
  const mine = ++turn;
  page?.leave?.();
  page = null;
  const [file, title] = ROUTES[where()] || [];
  document.title = `${title || 'Page not found'} · Schedmen`;
  frame();
  if (!keep) window.scrollTo(0, 0);
  if (!file) return show(content, h('h1', {}, 'This page doesn’t exist'), h('div', { class: 'card', css: { 'margin-top': '20px' } }, empty('missing', '404', 'The link may be old.', link('/', 'Go to Today', { class: 'button main' }))));
  try {
    const module = await waiting(content, 'Opening the page', import(file));
    if (mine !== turn) return undefined;
    const target = h('div', {});
    content.replaceChildren(target);
    const made = await module.default({ target, query: new URLSearchParams(location.search), alive: () => mine === turn });
    if (mine === turn) page = made || {}; else made?.leave?.();
  } catch (error) {
    if (mine === turn && !door) failed(content, error, () => open());
  }
  return undefined;
}

function failed(target, error, again) {
  if (cancelled(error)) return;
  if (!error.status && error.status !== 0) console.error(error);
  const gone = error.status === 404, offline = error.status === 0;
  const number = error.data?.number;
  show(target, h('div', { class: 'card' }, empty(gone ? 'missing' : offline ? 'updating' : 'broken', gone ? 'You can’t open this' : offline ? 'Schedmen doesn’t answer' : 'Something went wrong here',
    gone ? 'It belongs to somebody else, or it was deleted.' : offline ? 'It may be switched off or restarting.' : error.status ? error.message : 'This page broke. Your posts are safe.',
    [gone ? link('/', 'Go to Today', { class: 'button main' }) : button('Try again', again, { class: 'main' }),
      number && textButton('Copy the error number', async () => { await navigator.clipboard.writeText(number); toast('Copied'); }, { css: { 'margin-left': '16px' } })])));
}

// Loads data for a screen, draws it, and draws again when something changed on the server.
export async function live({ target, alive }, words, load, draw) {
  let data;
  const read = async () => { data = await load(); };
  try { await waiting(target, words, read()); } catch (error) { if (alive()) failed(target, error, () => open()); return {}; }
  if (!alive()) return {};
  const paint = () => draw(data, refresh);
  const refresh = async () => { await read(); if (alive()) paint(); };
  paint();
  return { refresh, paint };
}

async function pulse() {
  clearTimeout(pulseTimer);
  if (door) return;
  if (!document.hidden) {
    try {
      const news = await get('pulse');
      if (down) { down = false; toast('You’re back. Everything is up to date.'); shown = ''; }
      failures = 0;
      if (news.version !== version || news.held !== !app.me.alerts.some((alert) => alert.kind === 'second')) {
        await refreshMe();
        await page?.refresh?.();
      } else page?.tick?.();
    } catch (error) {
      if (error.status === 0 && ++failures >= 2) down = true;
    }
    if (!door) drawBanners();
  }
  pulseTimer = setTimeout(pulse, down ? 5000 : 8000);
}

async function showDoor(kind) {
  if (door) return;
  door = true;
  turn++;
  page?.leave?.();
  page = null;
  shell = null;
  document.title = 'Schedmen';
  const module = await import('./door.js');
  module.default(root, kind, toasts, start);
}

async function start() {
  door = false;
  shown = '';
  try { await refreshMe(); } catch (error) { if (!door) { root.replaceChildren(h('main', { class: 'plain' }, content), toasts); failed(content, error, start); } return; }
  await open();
  pulse();
}

// Safari leaves focus where it was when a button is clicked. A closed question then couldn't give it back.
document.addEventListener('click', (event) => { event.target.closest('button')?.focus({ preventScroll: true }); }, true);
document.addEventListener('click', (event) => {
  const target = event.target.closest('a[href]');
  if (!target || event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || target.target || target.download || target.origin !== location.origin) return;
  if (target.getAttribute('href').startsWith('#')) { event.preventDefault(); main.focus(); return; }
  if (!(target.pathname.split('/')[1] in ROUTES)) return;
  event.preventDefault();
  app.go(target.pathname + target.search + target.hash).then(() => { if (!content.contains(document.activeElement)) main.focus({ preventScroll: true }); });
});
addEventListener('popstate', () => { if (!door) open(); });
addEventListener('online', () => app.me && drawBanners());
addEventListener('offline', () => app.me && drawBanners());
addEventListener('unhandledrejection', (event) => { event.preventDefault(); complain(event.reason); });
document.addEventListener('visibilitychange', () => { if (!document.hidden && app.me && !door) pulse(); });
onSignedOut(showDoor);
start();
