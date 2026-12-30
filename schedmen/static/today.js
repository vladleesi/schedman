import { get } from './api.js';
import { app, live } from './app.js';
import { h, s, art, face, link, segments, show, empty } from './ui.js';
import { NAMES, rehearsal, plural, state } from './words.js';
import { city, clock, dayName, dayStart, deviceZone, dayWord, now, plusDays, span, today, wall } from './time.js';
import { look, mediaFiles } from './look.js';

const DONE = ['published', 'unconfirmed', 'failed', 'expired', 'publishing'];

// One card per thing to do, not one per post: ten posts held by one sign-in are one card.
function needs(trouble) {
  const cards = new Map();
  for (const item of trouble) {
    const network = NAMES[item.network], open = `/posts?tab=trouble&id=${item.id}`;
    const shared = item.state === 'blocked' && { signin: [`Sign in to ${network} again`, `Sign in to ${network}`, `/accounts?fix=${item.account}`, item.account], unlinked: [`Link ${item.handle} again`, 'Link it again', `/link?network=${item.network}&account=${item.account}`, item.account],
      cap: ['You’ve reached your limit for X', 'Change my limit', '/settings#limit', 'cap'], credit: ['No credit left on X', 'What to do', open, 'credit'] }[item.reason];
    if (shared) {
      const [title, act, href, key] = shared, card = cards.get(key) || { title, act, href, face: 'blocked', tone: 'pink', count: 0 };
      card.count++;
      card.text = `${plural(card.count, 'post')} ${card.count === 1 ? 'is' : 'are'} waiting for this.`;
      cards.set(key, card);
    } else if (item.state === 'unconfirmed') cards.set(item.id, { title: `Check a post on ${network}`, text: item.reason === 'restored' ? `“${item.title}” may have gone out before the backup came back.` : `${network} didn’t answer, so we don’t know if “${item.title}” went out.`, act: 'Check it', href: open, face: 'unconfirmed', tone: 'sun' });
    else if (item.state === 'expired') cards.set(item.id, { title: 'Pick a new time', text: `It was too late to send “${item.title}” to ${network}.`, act: 'Pick a new time', href: open, face: 'expired', tone: '' });
    else cards.set(item.id, { title: item.reason.startsWith('content:') ? 'Change a post' : 'Try a post again', text: `${item.reason.startsWith('content:') ? `${network} didn’t accept “${item.title}”` : `“${item.title}” couldn’t go to ${network}`}. Nothing was posted there.`, act: 'See what to do', href: open, face: 'failed', tone: 'coral' });
  }
  return [...cards.values()];
}

const groupBy = (items) => { const found = new Map(); for (const item of items) found.set(item.post, [...(found.get(item.post) || []), item]); return [...found.values()]; };

function card(items, ahead) {
  const zone = app.zone;
  return h('article', { class: 'card' }, h('div', { class: 'post-head' }, h('h3', {}, items[0].title),
    link(ahead ? `/write?id=${items[0].post}` : `/posts?tab=today&id=${items[0].id}`, ahead ? 'Edit' : 'See it', { class: 'text', 'aria-label': `${ahead ? 'Edit' : 'See it:'} ${items[0].title}`, 'data-key': `${ahead}-${items[0].post}` })),
  h('ul', {}, items.map((item) => {
    const { kind, word, note } = state(item);
    return h('li', { class: 'line' }, face(kind, 38), h('div', { class: 'fill' }, h('strong', {}, NAMES[item.network]), h('span', { class: 'soft' }, word + (kind === 'scheduled' || !note ? '' : `. ${note}`))), h('strong', {}, clock(item.due, zone)));
  })));
}

const chosen = { view: 'list', item: '', zone: '' };

function timeline(items, day, paint) {
  const zone = app.zone, start = dayStart(day, zone), end = dayStart(plusDays(day, 1), zone), at = now();
  const shownZone = chosen.zone || zone, zones = [...new Set([zone, deviceZone, ...items.map((item) => item.zone), 'UTC'])];
  const lanes = [...new Map(app.accounts.map((item) => [item.id, item])).values()].filter((item) => item.health !== 'unlinked' || items.some((post) => post.account === item.id));
  const spots = [at, ...items.map((item) => item.due)].filter((value) => value >= start && value < end);
  const from = Math.max(start, Math.min(start + 8 * 3600, ...spots.map((value) => start + Math.floor((value - start) / 3600) * 3600)));
  const until = Math.min(end, Math.max(start + 22 * 3600, ...spots.map((value) => start + Math.ceil((value - start + 1800) / 3600) * 3600)));
  const share = (value) => (value - from) / (until - from), left = (value) => `${(share(value) * 100).toFixed(3)}%`;
  const HEIGHT = 66, TOP = 58, y = (item) => TOP + lanes.findIndex((lane) => lane.id === item.account) * HEIGHT + HEIGHT / 2, tall = TOP + lanes.length * HEIGHT + 8;
  // Clocks of one account that would cover each other move apart a little, so each can be pressed. The written time stays exact.
  const spot = new Map();
  for (const lane of lanes) {
    let free = 0;
    for (const item of items.filter((post) => post.account === lane.id).sort((a, b) => a.due - b.due)) { const place = Math.max(share(item.due), free); spot.set(item, place); free = place + .037; }
  }
  const at100 = (item) => `${(spot.get(item) * 100).toFixed(3)}%`;
  const groups = groupBy(items).map((group) => group.sort((a, b) => y(a) - y(b))), picked = items.find((item) => item.id === chosen.item) || items.find((item) => item.due > at) || items.at(-1);
  const pick = (item) => () => { chosen.item = item.id; paint(); };
  const hours = [];
  for (let hour = from; hour < until; hour += 3600) if (Math.abs(hour - at) > 2700) hours.push(h('span', { css: { left: left(hour) } }, clock(hour, shownZone).slice(0, clock(hour, shownZone).endsWith('00') ? 2 : 5)));
  const chips = [];
  for (const group of groups.sort((a, b) => a[0].due - b[0].due)) {
    const place = share(group[0].due);
    let row = 0;
    while (chips.some((chip) => chip.row === row && place - chip.place < .15)) row++;
    chips.push({ place, row, node: h('button', { type: 'button', class: 'chip', 'data-key': `chip-${group[0].post}`, 'aria-pressed': group.includes(picked), css: { left: left(group[0].due), top: `${2 - row * 52}px` }, onclick: pick(group[0]) }, group[0].title) });
  }
  const lift = Math.max(0, ...chips.map((chip) => chip.row)) * 52;
  // A time goes right of its clock, or left when that side is taken. With no room at all it's left out: the clock's name and the list below still have it.
  const taken = new Map(lanes.map((lane) => [lane.id, items.filter((item) => item.account === lane.id).map((item) => [spot.get(item) - .024, spot.get(item) + .024, item.id])]));
  const side = (item) => {
    const place = spot.get(item), busy = taken.get(item.account) || [];
    for (const [flip, low, high] of [[false, place + .025, place + .09], [true, place - .09, place - .025]]) if (low > -.02 && high < 1.03 && !busy.some(([a, b, id]) => id !== item.id && a < high && b > low)) { busy.push([low, high, '']); return flip ? ' flip' : ' right'; }
    return '';
  };
  const nodes = items.map((item) => {
    const { kind, word } = state(item), where = side(item);
    return [h('button', { type: 'button', class: 'node', 'data-key': `node-${item.id}`, 'aria-pressed': item === picked, 'aria-label': `${item.title} on ${NAMES[item.network]}, ${clock(item.due, shownZone)}, ${word}`, css: { left: at100(item), top: `${y(item)}px` }, onclick: pick(item) }, face(kind, 38)),
      where && h('span', { class: `node-time${item.due < at ? ' gone' : ''}${where}`, 'aria-hidden': true, css: { left: at100(item), top: `${y(item)}px` } }, clock(item.due, shownZone))];
  });
  const family = groups.find((group) => group.includes(picked)) || [], inside = at >= from && at < until;
  const action = (item) => ({ published: ['See it', item.url || `/posts?tab=today&id=${item.id}`], unconfirmed: ['Check', `/posts?tab=trouble&id=${item.id}`], failed: ['Fix', `/posts?tab=trouble&id=${item.id}`], blocked: ['Fix', `/posts?tab=trouble&id=${item.id}`], paused: ['Open', `/posts?tab=today&id=${item.id}`] })[item.state] || ['Open', `/posts?tab=today&id=${item.id}`];
  return [h('section', { class: 'time-wrap', 'aria-label': 'Today by network' }, inside && h('div', { class: 'peeker wide-only', 'aria-hidden': true, css: { '--at': share(at) } }, art('now')),
    h('div', { class: 'card time-card', tabindex: 0, role: 'region', 'aria-label': 'Timeline, scrolls sideways' }, h('div', { class: 'time-in' },
      inside && h('div', { class: 'past', css: { width: `calc(170px + (100% - 208px) * ${share(at).toFixed(5)})` } }),
      h('label', { class: 'time-zone' }, h('span', { class: 'hide' }, 'Show times in'), h('select', { value: shownZone, 'data-key': 'time-zone', onchange: (event) => { chosen.zone = event.target.value; paint(); } }, zones.map((name) => h('option', { value: name }, city(name))))),
      h('div', { class: 'hours' }, hours, inside && h('span', { class: 'clock', 'aria-label': `It is ${clock(at, shownZone)}`, css: { left: left(at) } }, clock(at, shownZone))),
      h('div', { class: 'lanes', css: { height: `${tall}px`, 'margin-top': `${lift}px` } }, lanes.map((lane) => [h('div', { class: 'lane', css: { top: `${y({ account: lane.id }) - 20}px` } }, h('strong', {}, NAMES[lane.network]), h('span', { class: 'soft' }, lane.handle)), h('div', { class: 'track', css: { top: `${y({ account: lane.id }) - 1}px` } })]),
        s('svg', { class: 'threads', viewBox: `0 0 1000 ${tall}`, preserveAspectRatio: 'none', 'aria-hidden': true }, groups.map((group) => s('polyline', { class: group.includes(picked) ? 'on' : null, points: [`${share(group[0].due) * 1000},48`, ...group.map((item) => `${spot.get(item) * 1000},${y(item)}`)].join(' ') }))),
        chips.map((chip) => chip.node), nodes)))),
  picked && h('div', { class: 'compose' }, h('section', { class: 'card a', 'aria-label': 'Selected post' }, h('h2', {}, picked.title), family.toSorted((a, b) => a.due - b.due).map((item) => {
    const { kind, word, note } = state(item), [words, href] = action(item);
    return h('div', { class: 'line' }, face(kind, 38), h('div', { class: 'fill' }, h('strong', {}, `${NAMES[item.network]}, ${clock(item.due, shownZone)}`), h('span', { class: 'soft' }, note ? `${word}. ${note}` : word)), link(href, words, { class: 'text', 'aria-label': `${words}: ${item.title} on ${NAMES[item.network]}`, ...(href.startsWith('https') ? { target: '_blank', rel: 'noopener noreferrer' } : {}) }));
  })), h('section', { class: 'card b', 'aria-label': 'Preview' }, h('h2', {}, `How it looks on ${NAMES[picked.network]}`), look({ network: picked.network, person: picked.person, handle: picked.handle, text: picked.text, files: mediaFiles(picked.media, {}) })))];
}

export default async function draw(context) {
  const { target } = context;
  let day = today(app.zone);
  chosen.view = localStorage.getItem('today') === 'time' ? 'time' : 'list';
  if (!app.me.accounts.length) {
    show(target, h('div', { class: 'head' }, h('h1', {}, 'Today')), h('div', { class: 'card' }, empty('visit', 'Link your first account', 'Then your posts will show up here.', link('/welcome', 'Link an account', { class: 'button main' }))));
    return { profile: () => app.go('/') };
  }
  const load = () => { day = today(app.zone); return get('today', { profile: app.profile.id, from: dayStart(day, app.zone), to: dayStart(plusDays(day, 1), app.zone) }); };
  let drawn = '';
  const screen = await live(context, 'Getting today’s posts', load, (data) => {
    const at = now(), todo = needs(data.trouble), next = data.next, zone = app.zone;
    drawn = clock(at, zone);
    const ahead = data.items.filter((item) => !DONE.includes(item.state) && item.due > at || item.state === 'publishing' || (['scheduled', 'preparing', 'retry'].includes(item.state)));
    const earlier = data.items.filter((item) => !ahead.includes(item)), out = earlier.filter((item) => item.state === 'published').length;
    const paint = () => screen.paint();
    show(target, h('div', { class: 'head' }, h('div', {}, h('h1', {}, 'Today'), h('p', { class: 'soft' }, dayName(day))), h('span', { class: 'push' }),
      link('/updates', app.me.unread ? plural(app.me.unread, 'update') : 'Updates', { class: 'button slim', 'data-key': 'updates' }),
      segments('View', [['list', 'List'], ['time', 'Timeline']], chosen.view, (view) => { chosen.view = view; localStorage.setItem('today', view); paint(); })),
    todo.length ? h('section', { class: 'section', 'aria-labelledby': 'need' }, h('h2', { id: 'need' }, todo.length === 1 ? 'One thing needs you' : `${todo.length} things need you`), h('div', { class: 'grid even' }, todo.slice(0, 6).map((item) => h('div', { class: `card need ${item.tone}` }, h('div', { class: 'up' }, face(item.face, 52), h('div', {}, h('h3', {}, item.title), h('p', { class: 'small' }, item.text))), link(item.href, item.act, { class: 'button slim', 'aria-label': `${item.act}: ${item.title}` })))),
      todo.length > 6 && link('/posts?tab=trouble', `See all ${todo.length}`, { class: 'text' }))
      : data.items.length > 0 && h('p', { class: 'row section' }, face('published', 34), h('span', {}, h('strong', {}, 'All good. '), 'Nothing needs you right now.')),
    chosen.view === 'time' && data.items.length ? timeline(data.items, day, paint) : [
      next ? h('section', { class: 'card lav next', 'aria-label': 'Next post' }, art('next'), h('p', {}, h('span', { class: 'soft small', css: { display: 'block' } }, 'Next up'), h('strong', {}, next.title), ` goes to ${NAMES[next.network]} ${wall(next.due, zone).startsWith(day) ? '' : dayWord(wall(next.due, zone).slice(0, 10), zone) + ' '}at `, h('strong', {}, clock(next.due, zone)), '. ', h('span', { class: 'soft' }, next.due > at ? `In ${span(next.due - at)}.` : 'Any moment now.')))
        : null,
      ahead.length > 0 && h('section', { class: 'section', 'aria-labelledby': 'coming' }, h('h2', { id: 'coming' }, 'Coming up today'), h('div', { class: 'grid' }, groupBy(ahead).map((group) => card(group, true)))),
      earlier.length > 0 && h('section', { class: 'section', 'aria-labelledby': 'done' }, h('h2', { id: 'done' }, 'Earlier today'), h('div', { class: 'grid' }, groupBy(earlier).sort((a, b) => b.at(-1).due - a.at(-1).due).map((group) => card(group, false)))),
      !ahead.length && out > 0 && h('p', { class: 'row' }, face('published', 34), `That’s it for today. ${rehearsal.on ? `You practiced ${plural(out, 'post')}, and nothing left.` : `${plural(out, 'post')} went out.`}`),
      !data.items.length && h('div', { class: 'card' }, empty('empty', 'Nothing planned today', 'A good day to write something.', link('/write', 'Create post', { class: 'button main' })))]);
  });
  return { refresh: screen.refresh, profile: screen.refresh, tick: () => { if (today(app.zone) !== day) screen.refresh?.(); else if (clock(now(), app.zone) !== drawn && !target.contains(document.activeElement)) screen.paint?.(); } };
}
