import { get, post } from './api.js';
import { app, live } from './app.js';
import { ask, button, empty, face, field, h, icon, link, segments, show, slim, textButton, toast } from './ui.js';
import { NAMES, rehearsal, networks, state } from './words.js';
import { city, clock, dayName, dayStart, instants, plusDays, today, wall, weekday } from './time.js';

const TINT = { published: 'lime', scheduled: 'sky', preparing: 'lav', publishing: 'lav', retry: 'lav', late: 'sun', unconfirmed: 'sun', blocked: 'pink', failed: 'coral', paused: '', expired: '' };
const TROUBLE = ['unconfirmed', 'failed', 'blocked'], WAITING = ['scheduled', 'retry', 'preparing', 'blocked', 'paused'];
const saved = JSON.parse(localStorage.getItem('calendar') || '{}');
const view = { mode: slim() ? 'list' : 'month', status: 'all', hidden: [], ...saved, day: '' };
const keep = () => localStorage.setItem('calendar', JSON.stringify({ mode: view.mode, status: view.status, hidden: view.hidden }));

function range() {
  if (view.mode === 'week') { const start = plusDays(view.day, -weekday(view.day)); return [start, plusDays(start, 7)]; }
  const first = view.day.slice(0, 8) + '01', after = plusDays(first, 32).slice(0, 8) + '01';
  return view.mode === 'list' ? [first, after] : [plusDays(first, -weekday(first)), plusDays(after, (7 - weekday(after)) % 7)];
}
function step(count) {
  if (view.mode === 'week') view.day = plusDays(view.day, 7 * count);
  else view.day = plusDays(view.day.slice(0, 8) + '15', 30 * count).slice(0, 8) + '01';
}

// Posts of the same text at the same minute are one entry with several networks.
function entries(items, zone) {
  const found = new Map();
  for (const item of items) {
    const key = `${item.post}-${clock(item.due, zone)}-${wall(item.due, zone).slice(0, 10)}`;
    found.set(key, [...(found.get(key) || []), item]);
  }
  return [...found.values()];
}
const worst = (group) => ['failed', 'unconfirmed', 'blocked', 'late', 'publishing', 'retry', 'preparing', 'scheduled', 'paused', 'expired', 'published'].find((kind) => group.some((item) => state(item).kind === kind)) || 'scheduled';
const address = (group) => `/posts?id=${(group.find((item) => TROUBLE.includes(item.state)) || group[0]).id}`;

export async function move(group, day, done) {
  const zone = group[0].zone, time = wall(group[0].due, zone).slice(11);
  const when = field({ label: 'Day', type: 'date', value: day || wall(group[0].due, zone).slice(0, 10), min: today(zone) }), at = field({ label: 'Time', type: 'time', value: time });
  const summary = `“${group[0].title}” goes to ${networks(group.length)}${zone === app.zone ? '' : `, ${city(zone)} time`}.`;
  const moved = await ask({ title: day ? `Move it to ${dayName(day)}?` : 'Pick a new time', text: summary, yes: 'Move it', extra: h('div', { class: 'pair' }, when.node, at.node), action: async () => {
    const local = `${when.input.value}T${at.input.value}`, choices = instants(local, zone);
    let fold;
    if (choices.length > 1) { fold = await which(local, zone, choices); if (fold === undefined) return 'stay'; }
    let count = 0;
    for (const item of group) {
      try { await post(`publication/${item.id}/move`, { revision: item.revision, local, zone, ...(fold === undefined ? {} : { fold }) }); } catch (error) {
        if (!count) throw error;
        toast(`${count} of ${group.length} moved. ${NAMES[item.network]} stayed: ${error.message}`, { bad: true });
        await done();
        return false;
      }
      count++;
    }
    return true;
  } });
  if (moved) { toast('Moved'); await done(); }
}

// Clocks went back, so one wall time stands for two moments.
export async function which(local, zone, choices) {
  let fold = 0;
  const time = local.slice(11), day = local.slice(0, 10);
  const ok = await ask({ title: `There are two ${time}s that night`, text: `On ${dayName(day, { month: 'long', day: 'numeric' })}, clocks in ${city(zone)} go back, so ${time} comes around twice. Which one do you want?`, yes: 'Use this time', no: 'Pick another time',
    extra: h('fieldset', { class: 'stack', css: { 'margin-top': '16px' } }, h('legend', { class: 'hide' }, 'A time that happens twice'), choices.map((at, index) => h('label', { class: 'choice' }, h('input', { type: 'radio', name: 'fold', checked: index === 0, onchange: () => { fold = index; } }), h('strong', {}, index ? `The second ${time}` : `The first ${time}`), h('span', { class: 'soft' }, index ? 'after the clocks change' : 'before the clocks change')))) });
  return ok ? fold : undefined;
}

export default async function draw(context) {
  const { target } = context;
  view.day = /^\d{4}-\d\d-\d\d$/.test(context.query.get('day') || '') ? context.query.get('day') : today(app.zone);
  const load = () => { const [from, to] = range(); return get('calendar', { profile: app.profile.id, from: dayStart(from, app.zone), to: dayStart(to, app.zone) }); };
  let dragged = null;
  const screen = await live(context, 'Getting your posts', load, ({ items }) => {
    const zone = app.zone, now = today(zone), [from, to] = range(), change = () => { keep(); screen.paint(); }, goto = async () => { keep(); await screen.refresh(); };
    const accounts = app.accounts, shownNetworks = [...new Set(accounts.map((item) => item.network))];
    const wanted = { all: () => true, scheduled: (item) => ['scheduled', 'preparing', 'retry', 'publishing'].includes(item.state), published: (item) => item.state === 'published', paused: (item) => item.state === 'paused', trouble: (item) => TROUBLE.includes(item.state) || (item.state === 'expired' && item.reason === 'ask') }[view.status];
    const seen = items.filter((item) => !view.hidden.includes(item.account) && wanted(item)), byDay = new Map();
    for (const group of entries(seen, zone)) { const day = wall(group[0].due, zone).slice(0, 10); byDay.set(day, [...(byDay.get(day) || []), group]); }
    const title = view.mode === 'week' ? `${dayName(from, { month: 'short', day: 'numeric' })} to ${dayName(plusDays(to, -1), { month: 'short', day: 'numeric' })}` : dayName(view.day, { month: 'long', year: 'numeric' });
    const label = (account) => accounts.filter((item) => item.network === account.network).length > 1 ? `${NAMES[account.network]} ${account.handle}` : NAMES[account.network];
    const entry = (group) => {
      const kind = worst(group), movable = group.every((item) => WAITING.includes(item.state));
      return h('a', { class: `event box ${TINT[kind] ?? ''}`, href: address(group), 'data-key': `e-${group[0].id}`, draggable: movable, ondragstart: (event) => { dragged = group; event.dataTransfer.setData('text/plain', group[0].title); }, ondragend: () => { dragged = null; } },
        h('b', {}, face(kind, 24), clock(group[0].due, zone), h('span', { class: 'hide' }, state(group[0]).word)), h('span', {}, group[0].title), h('span', { class: 'soft' }, group.length > 2 ? networks(group.length) : group.map((item) => NAMES[item.network]).join(', ')));
    };
    const many = (day, all) => view.mode === 'month' && all.length > 4 ? [...all.slice(0, 3), textButton(`${all.length - 3} more`, () => { view.mode = 'week'; view.day = day; return goto(); }, { 'data-key': `more-${day}`, 'aria-label': `${all.length - 3} more on ${dayName(day)}` })] : all;
    const cell = (day) => h('div', { class: `day${day === now ? ' now' : ''}${day < now ? ' gone' : ''}${view.mode === 'month' && day.slice(0, 7) !== view.day.slice(0, 7) ? ' out' : ''}${view.mode === 'week' ? ' tall' : ''}`, role: 'group', 'aria-label': dayName(day),
      ondragover: (event) => { if (dragged && day >= now) event.preventDefault(); }, ondrop: (event) => { event.preventDefault(); const group = dragged; dragged = null; if (group && wall(group[0].due, zone).slice(0, 10) !== day) move(group, day, screen.refresh); } },
    h('header', {}, h('span', { class: 'big' }, String(+day.slice(8))), day >= now && link(`/write?day=${day}`, icon('M12 3v18M3 12h18', 18, 3.4), { 'aria-label': `Add a post on ${dayName(day)}` })), many(day, (byDay.get(day) || []).map(entry)));
    const days = [];
    for (let day = from; day < to; day = plusDays(day, 1)) days.push(day);
    const filtered = items.length && !seen.length;
    show(target, h('div', { class: 'head' }, h('h1', { css: { 'font-size': '2.375rem' } }, title), button('Earlier', () => { step(-1); return goto(); }, { class: 'slim', 'data-key': 'earlier' }), button('Later', () => { step(1); return goto(); }, { class: 'slim', 'data-key': 'later' }),
      now >= from && now < to ? null : textButton('Back to today', () => { view.day = now; return goto(); }), h('span', { class: 'push' }), segments('View', [['month', 'Month'], ['week', 'Week'], ['list', 'List']], view.mode, (mode) => { view.mode = mode; goto(); })),
    h('div', { class: 'row section', css: { 'margin-bottom': '16px' } }, shownNetworks.length > 0 && accounts.map((account) => h('label', { class: 'tick' }, h('input', { type: 'checkbox', 'data-key': `f-${account.id}`, checked: !view.hidden.includes(account.id), onchange: (event) => { view.hidden = view.hidden.filter((id) => id !== account.id); if (!event.target.checked) view.hidden.push(account.id); change(); } }), label(account))),
      h('label', { class: 'tick' }, h('span', {}, 'Show'), h('select', { css: { margin: 0 }, 'data-key': 'status', value: view.status, onchange: (event) => { view.status = event.target.value; change(); } }, [['all', 'Everything'], ['scheduled', 'Scheduled'], ['published', rehearsal.on ? 'Practiced' : 'Posted'], ['paused', 'Paused'], ['trouble', 'Needs you']].map(([key, words]) => h('option', { value: key }, words)))), h('span', { class: 'soft push' }, `Times are in ${city(zone)}`)),
    !seen.length && h('div', { class: 'section' }, filtered ? empty('calendar', 'No posts match', 'A filter hides them.', textButton('Show everything', () => { view.hidden = []; view.status = 'all'; change(); })) : empty('calendar', 'Nothing planned here', view.mode === 'list' ? 'Try Later, or write something.' : 'Press + on a day to add a post.')),
    view.mode === 'list' ? h('div', { class: 'stack' }, [...byDay].sort(([a], [b]) => a < b ? -1 : 1).map(([day, groups]) => h('section', { class: 'card list-day' }, h('h2', {}, dayName(day, { weekday: 'short', month: 'short', day: 'numeric' })), h('div', {}, groups.map((group) => h('div', { class: 'line first' }, h('a', { class: 'fill', href: address(group), 'data-key': `e-${group[0].id}` }, face(worst(group), 32), h('b', {}, clock(group[0].due, zone)), h('strong', {}, group[0].title), h('span', { class: 'soft' }, group.map((item) => `${NAMES[item.network]}, ${state(item).word.toLowerCase()}`).join('. '))),
      group.every((item) => WAITING.includes(item.state)) && textButton('Move', () => move(group, '', screen.refresh), { 'aria-label': `Move ${group[0].title}`, 'data-key': `m-${group[0].id}` })))))))
      : h('div', { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': `Calendar, ${title}` }, h('div', { class: 'card month' }, h('div', { class: 'week-days', 'aria-hidden': true }, ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((name) => h('span', {}, name))), h('div', { class: 'days' }, days.map(cell)))));
  });
  return { refresh: () => dragged ? undefined : screen.refresh?.(), profile: () => { view.hidden = []; return screen.refresh?.(); } };
}
