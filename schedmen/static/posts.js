import { get, post } from './api.js';
import { app, live } from './app.js';
import { move } from './calendar.js';
import { art, ask, button, empty, face, h, link, mainButton, segments, show, slim, textButton, toast } from './ui.js';
import { HOME, LATE, NAMES, list, rehearsal, plural, state, step, story } from './words.js';
import { city, clock, dayName, dayStart, dayWord, now, plusDays, today, wall, whenWords } from './time.js';
import { look, mediaFiles } from './look.js';

const TABS = [['today', 'Today'], ['trouble', 'Needs you'], ['coming', 'Coming up'], ['paused', 'Paused'], ['posted', 'Posted'], ['stopped', 'Cancelled or missed']];
const WAITING = ['scheduled', 'retry', 'preparing'];
const EMPTY = { trouble: ['published', 'Nothing needs you', 'Problems show up here, with a way to fix them.'], today: ['empty', 'Nothing planned today', 'A good day to write something.'], coming: ['empty', 'Nothing planned', 'Posts you schedule wait here.'],
  paused: ['empty', 'Nothing is paused', ''], posted: ['empty', 'Nothing posted yet', 'Posts show up here once a network confirms them.'], stopped: ['empty', 'Nothing here', ''] };
export const copyPost = async (key) => app.go(`/write?id=${(await post('draft/copy', { id: key })).id}`);

export default async function draw(context) {
  const { target, query } = context;
  const pages = { items: [], more: false };
  let tab = TABS.some(([key]) => key === query.get('tab')) ? query.get('tab') : 'today', chosen = query.get('id') || '', item = null, files = {}, looked = false;
  const read = (offset) => { const day = today(app.zone); return get('posts', { profile: app.profile.id, tab, from: dayStart(day, app.zone), to: dayStart(plusDays(day, 1), app.zone), offset }); };
  const open = async (key) => {
    item = await get(`publication/${key}`);
    files = item.media.length ? Object.fromEntries((await get(`post/${item.post}`)).media.map((file) => [file.id, file])) : {};
  };
  const load = async () => {
    const data = await read(0);
    while (data.items.length < pages.items.length && data.more) { const next = await read(data.items.length); data.items.push(...next.items); data.more = next.more; }
    Object.assign(pages, data);
    if (!chosen && !slim()) chosen = data.items[0]?.id || '';
    if (chosen) { try { await open(chosen); } catch (error) { if (error.status !== 404) throw error; item = null; chosen = ''; } } else item = null;
    return data;
  };
  const note = () => history.replaceState(null, '', `/posts?tab=${tab}${chosen ? `&id=${chosen}` : ''}`);
  const act = async (action, words, extra = {}) => {
    const answer = await post(`publication/${item.id}/${action}`, { revision: item.revision, ...extra });
    looked = false;
    if (answer.late) toast(`It’s already on its way to ${NAMES[item.network]}. We’ll show you what happened.`, { bad: true }); else if (words) toast(words);
    await screen.refresh();
  };
  const pick = async (key) => { chosen = key; looked = false; await open(key); note(); screen.paint(); const title = document.getElementById('chosen'); title?.focus({ preventScroll: true }); if (slim()) title?.closest('.card').scrollIntoView({ block: 'start' }); };

  const changeTime = (label = 'Pick a new time', props = {}) => button(label, () => move([item], '', screen.refresh), props);
  const postNow = (label, props) => button(label, () => ask({ title: 'Post it right now?', text: rehearsal.on ? 'This is practice, so nothing really goes out.' : `It goes to ${NAMES[item.network]} straight away.`, yes: 'Post it now', action: () => act('now', 'On its way') }), props);
  const cancel = () => button('Cancel it', () => ask({ title: 'Cancel this post?', text: `It won’t go to ${NAMES[item.network]}. You can make a copy later.`, yes: 'Yes, cancel it', no: 'Keep it', careful: true, action: () => act('cancel', 'Cancelled') }), { class: 'careful' });
  const drop = (label) => button(label, () => act('drop', 'Done'));
  const edit = (label, kind) => link(`/write?id=${item.post}&one=${item.account}`, label, { class: kind || 'button' });

  function actions() {
    const network = NAMES[item.network], external = { target: '_blank', rel: 'noopener noreferrer' }, content = item.reason.startsWith('content:');
    switch (state(item).kind) {
      case 'scheduled': case 'preparing': return [edit('Edit', 'button main'), changeTime(), button('Pause', () => act('pause', 'Paused')), postNow('Post now'), cancel()];
      case 'late': return [changeTime('Pick a new time', { class: 'main' }), cancel()];
      case 'retry': return [postNow('Try now', { class: 'main' }), changeTime(), cancel()];
      case 'published': return [item.url && link(item.url, `See it on ${network}`, { class: 'button main', ...external })];
      case 'blocked': return [{ signin: () => link(`/accounts?fix=${item.account}`, `Sign in to ${network}`, { class: 'button main' }), unlinked: () => link(`/link?network=${item.network}&account=${item.account}`, `Link ${item.handle} again`, { class: 'button main' }),
        cap: () => link('/settings#limit', 'Change my limit', { class: 'button main' }), credit: () => [link('https://console.x.com', 'Open X’s console', { class: 'button main', ...external }), button('I added credit, check again', async () => { await post('credit'); toast('Posts that were waiting are back in line'); await screen.refresh(); })] }[item.reason]?.(), cancel()];
      case 'failed': return [content ? edit('Change it', 'button main') : [changeTime('Pick a new time', { class: 'main' }), postNow('Try now')], drop(`Leave ${network} out`)];
      case 'paused': return [item.due > now() ? mainButton('Start again', () => act('start', 'It’s back in line')) : changeTime('Pick a new time', { class: 'main' }), edit('Edit'), cancel()];
      case 'expired': return [changeTime('Pick a new time', { class: 'main' }), postNow('Post now'), item.reason === 'ask' && drop('Don’t post it')];
      default: return [];
    }
  }
  const history_ = (extra) => h('details', { css: { 'margin-top': '12px' } }, h('summary', {}, 'What happened, step by step'), h('ul', { class: 'steps' }, item.events.map((event) => h('li', {}, h('strong', {}, wall(event.at, app.zone).slice(0, 10) === today(app.zone) ? clock(event.at, app.zone, true) : dayName(wall(event.at, app.zone).slice(0, 10), { month: 'short', day: 'numeric' }) + ' ' + clock(event.at, app.zone)), h('span', {}, step(event, item))))), extra);

  function unsure() {
    const network = NAMES[item.network], can = ['bluesky', 'threads'].includes(item.network) && item.reason !== 'restored', handle = encodeURIComponent(item.handle.replace(/^@/, ''));
    const page = { x: `https://x.com/${handle}`, bluesky: `https://bsky.app/profile/${handle}`, threads: `https://www.threads.com/@${handle}`, linkedin: 'https://www.linkedin.com/in/me/recent-activity/all/' }[item.network] || HOME[item.network];
    return [h('div', { class: 'asks' }, art('check')), h('h2', { id: 'chosen', tabindex: -1 }, 'Did this post go out?'), h('p', { css: { margin: '10px 0 18px' } }, item.reason === 'restored' ? [h('strong', {}, item.title), ` was planned for ${whenWords(item.due, item.zone, app.zone)}, but this backup is older than that. It may already be online.`]
      : ['We sent ', h('strong', {}, item.title), ` to ${network} at ${clock(item.sent || item.due, app.zone)}, but ${network} didn’t answer. It may already be online.`]),
    h('ol', { class: 'stack' }, h('li', { class: 'stack' }, h('strong', {}, `1. Look for it on ${network}`), link(page, `Open ${network}`, { class: 'button main', target: '_blank', rel: 'noopener noreferrer' })),
      h('li', { class: 'stack' }, h('strong', {}, '2. Is it there?'), looked ? h('div', { class: 'box sun stack', role: 'alert' }, h('p', {}, h('strong', {}, 'Post it again?'), ' If it’s already online after all, people will see it twice.'), mainButton('Yes, post it again', () => act('again', 'On its way'), { 'data-key': 'again' }), button('Don’t post it again', () => act('drop', 'Done')), button('Go back', () => { looked = false; screen.paint(); }))
        : h('div', { class: 'pair' }, button('Yes, it’s there', () => act('found', 'Good. Marked as posted'), { 'data-key': 'again' }), button('No, it isn’t', () => { looked = true; screen.paint(); })))),
    history_(can && textButton(`Ask ${network} again`, async () => { const answer = await post(`publication/${item.id}/look`, { revision: item.revision }); toast(answer.state === 'published' ? `Found it. It’s on ${network}` : answer.state === 'unconfirmed' ? `${network} still can’t tell us` : `It isn’t on ${network}, so we’re sending it again safely`); await screen.refresh(); }))];
  }

  function aside() {
    if (!item) return null;
    const network = NAMES[item.network], { kind, word } = state(item), others = item.siblings.filter((other) => other.id !== item.id), zone = app.zone;
    const facts = [['Where', `${network}, ${item.handle}`], ['Planned for', `${dayWord(wall(item.due, zone).slice(0, 10), zone).replace(/^on /, '')} at ${clock(item.due, zone)}`], item.zone !== zone && ['Its own time', `${wall(item.due, item.zone).slice(11)} in ${city(item.zone)}`], item.sent && kind !== 'scheduled' && ['Sent', clock(item.sent, zone, true)],
      WAITING.includes(item.state) && ['If it’s late', LATE[item.late]], others.length > 0 && ['Also on', others.map((other) => `${NAMES[other.network]} (${state({ ...item, ...other, reason: '' }).word.toLowerCase()})`).join(', ')]].filter(Boolean);
    return h('div', { class: 'card' }, item.state === 'unconfirmed' ? unsure() : [h('div', { class: 'title' }, face(kind, 52), h('h2', { id: 'chosen', tabindex: -1 }, word)), h('p', { css: { margin: '14px 0' } }, story(item, zone)),
      h('dl', { class: 'facts' }, facts.map(([key, value]) => h('div', {}, h('dt', {}, key), h('dd', {}, value)))), h('div', { class: 'stack', css: { 'margin-top': '18px' } }, actions(), textButton('Make a copy', () => copyPost(item.post), { class: 'center' })), history_()],
    h('h3', { css: { margin: '24px 0 10px' } }, item.state === 'published' && !rehearsal.on ? 'What people see' : `How it looks on ${network}`), look({ network: item.network, person: item.person, handle: item.handle, text: item.text, files: mediaFiles(item.media, files) }));
  }

  const screen = await live(context, 'Getting your posts', load, () => {
    const zone = app.zone, { items, counts } = pages, waiting = items.filter((row) => WAITING.includes(row.state)), broken = items.filter((row) => row.state === 'failed' && !row.reason.startsWith('content:'));
    const bulk = tab === 'trouble' ? broken : waiting, retry = tab === 'trouble';
    const who = list([...new Set(bulk.map((row) => row.network === 'linkedin' ? 'LinkedIn' : row.handle))]);
    const group = bulk.length > 0 && button(retry ? `Try ${plural(bulk.length, 'post')} again` : `Pause ${plural(bulk.length, 'post')}`, async () => {
      let answer;
      const done = await ask({ title: retry ? `Try ${plural(bulk.length, 'post')} again?` : `Pause ${plural(bulk.length, 'post')}?`, text: retry ? `On ${who}. Posts that are already up stay as they are.` : `On ${who}. They wait until you start them again.`, yes: retry ? `Try ${bulk.length} again` : `Pause ${plural(bulk.length, 'post')}`,
        action: async () => { answer = await post('bulk', { action: retry ? 'now' : 'pause', items: bulk.map((row) => ({ id: row.id, revision: row.revision })) }); } });
      if (!done) return;
      const word = retry ? 'on their way' : 'paused';
      if (answer.missed.length) toast(`${answer.done} ${word}. ${plural(answer.missed.length, 'post')} had already moved on: ${answer.missed.map((row) => `“${row.title}” on ${NAMES[row.network]}`).join(', ')}.`, { bad: true }); else toast(`${plural(answer.done, 'post')} ${word}`);
      await screen.refresh();
    }, { class: 'slim' });
    show(target, h('div', { class: 'split' }, h('section', { class: 'most', 'aria-label': 'Posts' }, h('div', { class: 'head' }, h('h1', {}, 'All posts'), h('span', { class: 'push' }), group, link('/results', 'See results', { class: 'button slim' })),
      segments('Which posts', TABS.map(([key, words]) => [key, `${rehearsal.on && key === 'posted' ? 'Practiced' : words} ${counts[key]}`]), tab, (key) => { tab = key; chosen = ''; item = null; pages.items = []; note(); return screen.refresh().then(note); }, { class: 'tabs' }),
      items.length ? h('div', { class: 'card table', tabindex: 0, role: 'region', 'aria-label': 'List of posts' }, h('table', { class: 'queue' }, h('thead', {}, h('tr', {}, ['Time', 'Post', 'Where', 'Status'].map((words) => h('th', { scope: 'col' }, words)))), h('tbody', {}, items.map((row) => {
        const { kind, word, note: more } = state(row), day = wall(row.due, zone).slice(0, 10);
        return h('tr', { class: row.id === chosen ? 'on' : null }, h('td', {}, h('b', {}, clock(row.due, zone)), h('span', { class: 'soft' }, day === today(zone) ? 'Today' : dayName(day, { weekday: 'short', month: 'short', day: 'numeric' }))), h('td', {}, h('button', { type: 'button', 'data-key': `row-${row.id}`, 'aria-pressed': row.id === chosen, onclick: () => pick(row.id).catch((error) => toast(error.message, { bad: true })) }, row.title)),
          h('td', {}, h('strong', {}, NAMES[row.network]), h('span', { class: 'soft' }, row.handle)), h('td', {}, h('span', { class: 'status' }, face(kind, 34), h('span', {}, h('strong', {}, word), h('span', { class: 'soft' }, more)))));
      })))) : h('div', { class: 'card' }, EMPTY[tab][0] === 'published' ? h('div', { class: 'none' }, face('published', 90), h('div', {}, h('h3', {}, EMPTY[tab][1]), h('p', {}, EMPTY[tab][2]))) : empty(EMPTY[tab][0], EMPTY[tab][1], EMPTY[tab][2], link('/write', 'Create a post', { class: 'button' }))),
      pages.more && h('p', { css: { 'margin-top': '18px' } }, button('Show more', async () => { const next = await read(items.length); pages.items.push(...next.items); pages.more = next.more; screen.paint(); }))),
    item && h('aside', { class: 'rest', 'aria-label': 'Selected post' }, aside())));
  });
  return { refresh: screen.refresh, profile: () => app.go('/posts') };
}
