import { get } from './api.js';
import { app, live } from './app.js';
import { empty, face, field, h, link, show } from './ui.js';
import { NAMES, rehearsal, plural } from './words.js';
import { dayName, dayStart, plusDays, today } from './time.js';

const wait = (seconds) => seconds === null ? '–' : seconds < 60 ? `${seconds < 1 ? '<1' : Math.round(seconds)} s` : seconds < 3600 ? `${Math.round(seconds / 60)} min` : `${(seconds / 3600).toFixed(1)} h`;
let period = 'month0';

export default async function draw(context) {
  const load = () => {
    const zone = app.zone, day = today(zone);
    let from, to = plusDays(day, 1);
    if (period.startsWith('month')) { let first = day.slice(0, 8) + '01', after = plusDays(first, 32).slice(0, 8) + '01'; for (let count = +period.slice(5); count > 0; count--) { after = first; first = plusDays(first, -1).slice(0, 8) + '01'; } from = first; to = after; } else from = plusDays(day, -period + 1);
    return get('results', { profile: app.profile.id, from: dayStart(from, zone), to: dayStart(to, zone) });
  };
  const screen = await live(context, 'Counting', load, (data) => {
    const sum = (key) => data.table.reduce((total, row) => total + row[key], 0), posted = sum('posted'), failed = sum('failed'), open = sum('unsure') + sum('held'), finished = posted + failed;
    const most = Math.max(1, ...data.table.map((row) => row.posted + row.failed + row.unsure + row.held));
    let first = today(app.zone).slice(0, 8) + '01';
    const months = [0, 1, 2].map((count) => { const found = [`month${count}`, dayName(first, { month: 'long', year: 'numeric' })]; first = plusDays(first, -1).slice(0, 8) + '01'; return found; });
    const choose = field({ label: 'Period', options: [...months, ['7', 'Last 7 days'], ['90', 'Last 90 days']], value: period, 'data-key': 'period', onchange: (event) => { period = event.target.value; screen.refresh(); } });
    const stat = (big, words, more) => h('div', { class: 'card stat' }, h('span', { class: 'big' }, big), h('strong', {}, words), h('p', { class: 'soft' }, more));
    const said = (row) => {
      const network = NAMES[row.network], many = plural(row.n, 'post'), open = (tab) => `/posts?tab=${tab}&id=${row.id}`;
      if (row.state === 'blocked') return ['blocked', { signin: `${many} ${row.n === 1 ? 'is' : 'are'} waiting for you to sign in to ${network}`, unlinked: `${many} ${row.n === 1 ? 'is' : 'are'} waiting for an unlinked ${network} account`, cap: `${many} ${row.n === 1 ? 'is' : 'are'} over your limit for X`, credit: `${many} ${row.n === 1 ? 'is' : 'are'} waiting for credit on X` }[row.reason], ...(row.reason === 'signin' ? ['Sign in', `/accounts?fix=${row.account}`] : row.reason === 'cap' ? ['Change my limit', '/settings#limit'] : ['See it', open('trouble')])];
      if (row.state === 'unconfirmed') return ['unconfirmed', `${many} on ${network} need${row.n === 1 ? 's' : ''} a check`, 'Check it', open('trouble')];
      if (row.state === 'expired') return ['expired', `${many} missed ${row.n === 1 ? 'its' : 'their'} time on ${network}`, 'See it', open(row.reason === 'ask' ? 'trouble' : 'stopped')];
      return ['failed', row.reason.startsWith('content:') ? `${many} ${row.n === 1 ? 'wasn’t' : 'weren’t'} accepted by ${network}` : `${many} couldn’t reach ${network}`, 'See it', open('trouble')];
    };
    show(context.target, h('div', { class: 'head' }, h('div', {}, h('h1', {}, 'Results'), h('p', { class: 'soft' }, 'Did your posts go out? This is about posting, not likes.')), h('div', { class: 'push', css: { width: '230px' } }, choose.node)),
      h('div', { class: 'grid even stats section' }, stat(String(posted), rehearsal.on ? `practice post${posted === 1 ? '' : 's'}` : posted === 1 ? 'post went out' : 'posts went out', rehearsal.on ? 'Nothing went to a network.' : 'One post on one network counts as one.'),
        stat(finished ? `${Math.floor(posted / finished * 100)}%` : '–', 'of finished posts worked', finished ? `${posted} out of ${finished}.${open ? ` The ${open} still open ${open === 1 ? 'isn’t' : 'aren’t'} counted.` : ''}` : 'No post has finished in this period.'),
        stat(wait(data.typical), 'typical delay', data.slowest === null ? 'Nothing to measure yet.' : `The slowest started ${wait(data.slowest)} after its time.`), stat(finished || data.again.n ? String(data.again.n) : '–', 'needed a second try', data.again.n ? `${data.again.ok === data.again.n ? 'All of them' : `${data.again.ok} of them`} worked in the end.` : 'Every post left on its first try.')),
      data.table.length ? h('section', { class: 'card section' }, h('h2', { id: 'net' }, 'By network'), h('table', { class: 'results', 'aria-labelledby': 'net' }, h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Network'), h('th', { scope: 'col' }, 'All together'), [rehearsal.on ? 'Practiced' : 'Posted', 'Not posted', 'Please check', 'On hold'].map((words) => h('th', { scope: 'col', class: 'num' }, words)))),
        h('tbody', {}, data.table.map((row) => h('tr', {}, h('td', {}, h('strong', {}, NAMES[row.network])), h('td', {}, h('div', { class: 'bar', 'aria-hidden': true, css: { width: `${(row.posted + row.failed + row.unsure + row.held) / most * 100}%` } }, ['posted', 'failed', 'unsure', 'held'].filter((key) => row[key]).map((key) => h('i', { class: key, css: { flex: `${row[key]} 1 0` } })))),
          [['posted', rehearsal.on ? 'Practiced' : 'Posted'], ['failed', 'Not posted'], ['unsure', 'Please check'], ['held', 'On hold']].map(([key, words]) => h('td', { class: row[key] ? 'num' : 'num soft', 'data-name': words }, row[key] ? h('strong', {}, String(row[key])) : '0')))))))
        : h('div', { class: 'card section' }, empty('empty', 'No results yet', 'No post was due in this period.')),
      data.wrong.length > 0 && h('section', { class: 'card' }, h('h2', { css: { 'margin-bottom': '10px' } }, 'What went wrong'), data.wrong.map((row) => { const [look, words, act, href] = said(row); return h('div', { class: 'line' }, face(look, 38), h('div', { class: 'fill' }, words), link(href, act, { class: 'text', 'aria-label': `${act}: ${words}` })); })));
  });
  return { refresh: screen.refresh, profile: screen.refresh };
}
