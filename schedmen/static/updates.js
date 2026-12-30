import { get, post } from './api.js';
import { app, live } from './app.js';
import { button, empty, face, h, link, show } from './ui.js';
import { NAMES, list, rehearsal, networks, plural, size } from './words.js';
import { clock, dayName, dayWord, today, wall } from './time.js';

// Returns [face, words, action label, address] for one update.
function tell({ kind, detail }) {
  const network = NAMES[detail.network], open = detail.id && `/posts?tab=trouble&id=${detail.id}`, zone = app.zone;
  switch (kind) {
    case 'posted': if (rehearsal.on) return ['published', `“${detail.title}” was practice. Nothing went to a network`, 'See it', `/posts?tab=posted&id=${detail.id}`]; return ['published', detail.networks.length === detail.total && detail.total > 1 ? `“${detail.title}” is up on all ${networks(detail.total)}` : `“${detail.title}” is up on ${list(detail.networks.map((name) => NAMES[name]))}`, 'See it', `/posts?tab=posted&id=${detail.id}`];
    case 'unconfirmed': return ['unconfirmed', `${network} didn’t answer about “${detail.title}”`, 'Check it', open];
    case 'failed': return ['failed', detail.reason === 'content' ? `${network} didn’t accept “${detail.title}”` : `“${detail.title}” couldn’t go to ${network}`, 'See what to do', open];
    case 'expired': return ['expired', `It was too late to send “${detail.title}” to ${network}`, 'See it', detail.reason === 'ask' ? open : `/posts?tab=stopped&id=${detail.id}`];
    case 'signin': return ['blocked', `${network} needs you to sign in again.${detail.count ? ` ${plural(detail.count, 'post')} ${detail.count === 1 ? 'is' : 'are'} on hold.` : ''}`, 'Sign in', '/accounts'];
    case 'ending': return ['late', `${network} will ask you to sign in again ${dayWord(wall(detail.at, zone).slice(0, 10), zone)}`, 'Sign in now', '/accounts'];
    case 'cap': return ['blocked', 'You’ve reached your limit for X, so we stopped posting there', 'Change my limit', '/settings#limit'];
    case 'credit': return ['blocked', 'X says there’s no credit left', 'See what to do', open];
    case 'off': return ['expired', `Schedmen was off from ${clock(detail.from, zone)} to ${clock(detail.to, zone)}. ${plural(detail.count, 'post')} ${detail.count === 1 ? 'was' : 'were'} due in that time`, 'See the posts', '/posts?tab=today'];
    case 'backup': return ['published', 'Last night’s backup is done'];
    case 'backup failed': return ['failed', 'The backup didn’t work', 'See why', '/settings'];
    case 'export': return ['published', `Your copy is ready, ${size(detail.size)}`, 'Download', '/api/copy'];
    default: return ['scheduled', kind];
  }
}

export default async function draw(context) {
  const screen = await live(context, 'Getting your updates', () => get('updates'), ({ items }) => {
    const zone = app.zone, unread = items.filter((item) => !item.read).length, days = new Map();
    for (const item of items) { const day = wall(item.at, zone).slice(0, 10); days.set(day, [...(days.get(day) || []), item]); }
    show(context.target, h('div', { class: 'head' }, h('div', {}, h('h1', {}, 'Updates'), h('p', { class: 'soft', role: 'status' }, unread ? `${unread} new` : 'You’ve seen everything')),
      unread > 0 && button('Mark all as read', async () => { await post('updates/read', { upto: Math.max(...items.map((item) => item.at)) }); await app.reload(); await screen.refresh(); }, { class: 'push slim' })),
    items.length ? [...days].map(([day, found]) => h('section', { class: 'card section' }, h('h2', {}, day === today(zone) ? 'Today' : dayWord(day, zone) === 'yesterday' ? 'Yesterday' : dayName(day)), h('ul', {}, found.map((item) => {
      const [look, words, act, href] = tell(item);
      return h('li', { class: 'line' }, face(look, 38), h('div', { class: 'fill' }, !item.read && [h('span', { class: 'pill' }, 'New'), ' '], words, h('span', { class: 'soft' }, clock(item.at, zone))), act && link(href, act, { class: 'text', 'aria-label': `${act}: ${words}`, download: href === '/api/copy' }));
    })))) : h('div', { class: 'card' }, empty('empty', 'No updates yet', 'We’ll tell you here when a post goes out, or needs you.')),
    items.length > 0 && h('p', { class: 'soft small' }, 'The same problem shows up once, not every minute. Updates are kept for 30 days.'));
  });
  return { refresh: screen.refresh, profile: () => {} };
}
