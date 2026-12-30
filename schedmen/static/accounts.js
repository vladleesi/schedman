import { get, post } from './api.js';
import { app, open } from './app.js';
import { art, ask, button, empty, face, field, h, link, mainButton, point, show, textButton, toast } from './ui.js';
import { NAMES, dollars, lateOptions, plural } from './words.js';
import { clock, dayName, dayWord, deviceZone, now, span, today, wall, zones } from './time.js';

const capital = (words) => words[0].toUpperCase() + words.slice(1);
const zoneOptions = (extra) => [...(extra || []), ...zones().map((name) => [name, name.replaceAll('_', ' ')])];

// The settings of a profile, used for a new one and for changing one.
function profileFields(item) {
  const name = field({ label: 'Name', value: item.name, maxlength: 60 }), about = field({ label: 'About', hint: 'Only you see this.', value: item.about, maxlength: 300 });
  const zone = field({ label: 'Time zone', hint: 'Posts you already planned keep their time.', options: zoneOptions(), value: item.zone }), late = field({ label: 'If Schedmen was switched off', hint: 'You can change this for a single post too.', options: lateOptions, value: item.late });
  return { nodes: h('div', { class: 'grid even' }, name.node, about.node, zone.node, late.node), save: async () => {
    if (!name.input.value.trim()) { name.wrong('Add the name.'); name.input.focus(); return null; }
    try { return await post('profile', { ...(item.id ? { id: item.id } : {}), name: name.input.value, about: about.input.value, zone: zone.input.value, late: late.input.value }); } catch (error) { point(error, { name }); return null; }
  } };
}

export default async function draw({ target, query, alive }) {
  let held = {}, dirty = false;
  const release = new Map();
  const signIn = (account) => app.me.practice || account.network === 'bluesky' ? app.go(`/link?network=${account.network}&account=${account.id}`) : post('link', { network: account.network, profile: account.profile, account: account.id }).then(({ go }) => { location.href = go; }, (error) => { if (error.kind !== 'setup') throw error; return app.go(`/settings?setup=${account.network}`); });

  async function load() {
    held = {};
    for (const account of app.accounts.filter((item) => item.held)) held[account.id] = (await get(`held/${account.id}`)).items.filter((item) => ['signin', 'unlinked'].includes(item.reason));
  }

  function waitingCard(account) {
    const items = held[account.id] || [], network = NAMES[account.network], ready = account.health === 'ok', zone = app.zone, at = now();
    if (ready && !items.length) return null;
    const rows = items.map((item) => {
      const past = item.due <= at, key = item.id, chosen = release.get(key) || { choice: past ? '' : 'keep', local: '' };
      release.set(key, chosen);
      const when = h('div', { class: 'pair', hidden: chosen.choice !== 'new' }), day = h('input', { type: 'date', min: today(item.zone), value: chosen.local.slice(0, 10), 'aria-label': `New day for ${item.title}` }), time = h('input', { type: 'time', value: chosen.local.slice(11), 'aria-label': `New time for ${item.title}` });
      const read = () => { chosen.local = day.value && time.value ? `${day.value}T${time.value.slice(0, 5)}` : ''; };
      day.onchange = read; time.onchange = read;
      when.append(day, time);
      return h('div', { class: 'line' }, face('blocked', 34), h('div', { class: 'fill' }, h('strong', {}, item.title), h('span', { class: 'soft' }, `${capital(dayWord(wall(item.due, zone).slice(0, 10), zone).replace(/^on /, ''))} at ${clock(item.due, zone)}. ${past ? 'Its time has passed' : `In ${span(item.due - at)}`}`),
        ready && [h('select', { 'aria-label': `What happens to ${item.title}`, value: chosen.choice, 'data-key': `r-${key}`, onchange: (event) => { chosen.choice = event.target.value; when.hidden = chosen.choice !== 'new'; if (!when.hidden) day.focus(); } }, past && h('option', { value: '' }, 'Choose'), h('option', { value: 'keep' }, past ? 'Post it now' : 'Keep its time'), h('option', { value: 'new' }, 'Pick a new time'), h('option', { value: 'skip' }, 'Skip it')), when]));
    });
    const send = mainButton(`Save for ${plural(items.length, 'post')}`, async () => {
      const list = items.map((item) => ({ id: item.id, revision: item.revision, ...release.get(item.id) }));
      const open_ = list.find((item) => !item.choice || (item.choice === 'new' && !item.local));
      if (open_) { toast('Choose what happens to each post first.', { bad: true }); document.querySelector(`[data-key="r-${open_.id}"]`)?.focus(); return; }
      await post('release', { account: account.id, items: list.map(({ local, choice, ...item }) => ({ ...item, choice, ...(choice === 'new' ? { local, zone: items.find((row) => row.id === item.id).zone } : {}) })) });
      release.clear();
      toast('Done. They’re back in line.');
      await app.reload();
      await redraw();
    }, { class: 'full' });
    return h('div', { class: 'card', id: `fix-${account.id}` }, h('div', { class: 'asks pinky' }, art('signin-again')), h('h2', {}, ready ? 'You’re signed in!' : account.health === 'unlinked' ? `Link ${account.handle} again` : `Sign in to ${network} again`),
      h('p', { css: { margin: '10px 0 18px' } }, ready ? 'What should happen to these posts?' : account.health === 'unlinked' ? `These posts are for ${account.handle} on ${network}. They wait until you link the same account again.` : `${network} asks for this from time to time. After you sign in, you decide what happens to the posts below.`),
      !ready && mainButton(account.health === 'unlinked' ? 'Link it again' : `Sign in to ${network}`, () => signIn(account), { class: 'full', 'data-key': `sign-${account.id}` }), items.length > 0 && [h('h3', { css: { margin: '20px 0 8px' } }, ready ? '' : 'On hold until then'), rows, ready && send]);
  }

  function redrawNow() {
    const profile = app.profile, accounts = app.accounts, linked = app.linked, month = dayName(today(app.zone), { month: 'long' }), at = now();
    const settings = profileFields(profile), hidden = app.me.profiles.filter((item) => item.hidden), only = app.me.profiles.filter((item) => !item.hidden).length < 2;
    settings.nodes.addEventListener('input', () => { dirty = true; });
    const planned = linked.reduce((sum, item) => sum + item.planned, 0);
    const row = (account) => {
      const ending = account.network === 'linkedin' && account.health === 'ok' && account.expires && account.expires - at < 7 * 86400, network = NAMES[account.network];
      return h('div', { class: 'line roomy' }, face(account.health !== 'ok' ? 'blocked' : ending ? 'late' : 'published', 54), h('div', { class: 'fill' }, h('div', { css: { 'font-size': '1.1875rem' } }, h('strong', {}, network), ' ', account.handle),
        account.health !== 'ok' ? h('span', { class: 'bad' }, 'Please sign in again.') : ending ? h('span', {}, `LinkedIn will ask you to sign in again ${dayWord(wall(account.expires, app.zone).slice(0, 10), app.zone)}.`) : h('span', {}, h('strong', {}, 'Working fine. '), h('span', { class: 'soft inline' }, account.network === 'x' ? `X charges for every post. ${dollars(app.me.money.spent)} so far in ${month}.` : account.network === 'linkedin' ? 'Posts as you, not as a company.' : '')),
        h('details', {}, h('summary', {}, 'Its own time zone'), field({ label: `Time zone for ${network}`, hint: 'Used when you give each network its own time.', options: zoneOptions([['', `Same as ${profile.name}`]]), value: account.zone, onchange: async (event) => { await post(`account/${account.id}/zone`, { zone: event.target.value }); toast('Saved'); } }).node)),
      h('div', { class: 'ends' }, account.health !== 'ok' || ending ? textButton(ending ? 'Sign in now' : 'Sign in', () => signIn(account), { 'aria-label': `Sign in to ${network}` }) : null,
        textButton('Unlink', () => ask({ title: `Unlink ${account.handle}?`, text: account.planned ? `Its ${plural(account.planned, 'planned post')} will stay on hold until you link it again.` : 'You can link it again at any time.', yes: 'Yes, unlink it', no: 'Keep it', careful: true, action: () => post(`account/${account.id}/unlink`) }).then(async (yes) => { if (yes) { toast('Unlinked'); await app.reload(); await redraw(); } }), { 'aria-label': `Unlink ${network} ${account.handle}` }),
        h('span', { class: 'soft small' }, account.held ? `${plural(account.held, 'post')} on hold` : `${plural(account.planned, 'post')} planned`)));
    };
    const cards = accounts.map((account) => (account.health !== 'ok' || (held[account.id] || []).length) && waitingCard(account)).filter(Boolean);
    show(target, h('div', { class: 'head' }, h('div', {}, h('h1', {}, 'Accounts'), h('p', { class: 'soft' }, `Where ${profile.name} posts to`)), link('/link', 'Link an account', { class: 'button main push' })),
      h('div', { class: 'split' }, h('div', { class: 'most stack wide' }, h('section', { class: 'card', 'aria-label': 'Linked accounts' }, linked.length ? linked.map(row) : empty('link', 'No accounts linked', 'Link one, and your posts can go there.')),
        h('section', { class: 'card', 'aria-labelledby': 'ps' }, h('h2', { id: 'ps', css: { 'margin-bottom': '14px' } }, `Settings for ${profile.name}`), settings.nodes, h('p', { css: { margin: '18px 0' } }, mainButton('Save', async () => { if (await settings.save()) { dirty = false; toast('Saved'); await app.reload(); } })),
          h('div', { class: 'line' }, h('p', { class: 'fill soft' }, only ? 'You need at least one profile, so this one can’t be hidden or deleted.' : 'Hiding keeps everything. Deleting doesn’t.'), !only && [button('Hide this profile', () => ask({ title: `Hide ${profile.name}?`, text: planned ? `${plural(planned, 'planned post')} will still go out.` : 'You can show it again here.', yes: 'Hide it', action: () => post(`profile/${profile.id}/hide`) }).then(async (yes) => { if (yes) { await app.reload(); await redraw(); } })),
            button('Delete profile', () => ask({ title: `Delete ${profile.name}?`, text: `${planned ? `${plural(planned, 'planned post')} won’t go out. ` : ''}Its drafts and history are deleted too. Posts already online stay online. You can’t undo this.`, yes: 'Delete it', no: 'Keep it', careful: true, action: () => post(`profile/${profile.id}/delete`) }).then(async (yes) => { if (yes) { toast('Profile deleted'); await app.reload(); await redraw(); } }), { class: 'careful' })])),
        h('section', { class: 'card', 'aria-labelledby': 'pp' }, h('h2', { id: 'pp' }, 'Your profiles'), h('p', { css: { margin: '8px 0 12px' } }, 'Each profile has its own accounts, drafts and time zone, for example one for work and one for you.'),
          hidden.map((item) => h('div', { class: 'line' }, h('span', { class: 'fill' }, h('strong', {}, item.name), h('span', { class: 'soft' }, 'Hidden')), textButton('Show it again', async () => { await post(`profile/${item.id}/show`); await app.reload(); await redraw(); }, { 'aria-label': `Show ${item.name} again` }))),
          button('Add a profile', async () => { const form = profileFields({ name: '', about: '', zone: deviceZone, late: 'window' }); let made; if (await ask({ title: 'New profile', yes: 'Add it', extra: form.nodes, action: async () => { made = await form.save(); return made ? true : 'stay'; } })) { localStorage.setItem('profile', made.id); await app.reload(); await redraw(); toast('Profile added'); } }))),
      cards.length > 0 && h('aside', { class: 'rest stack wide', 'aria-label': 'Needs signing in' }, cards)));
  }
  async function redraw() { await load(); if (alive()) redrawNow(); }
  await redraw();
  if (query.get('fix')) document.getElementById(`fix-${query.get('fix')}`)?.scrollIntoView({ block: 'nearest' });
  return { refresh: () => { if (!dirty && !target.querySelector('details[open]') && !target.contains(document.activeElement)) return redraw(); return undefined; }, profile: () => open() };
}
