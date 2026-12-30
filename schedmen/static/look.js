// How a post will look on each network. Close, but each app may show it a little differently.
import { h, icon } from './ui.js';
import { LINK, trim, cut } from './rules.js';
import { NAMES } from './words.js';

const ICONS = {
  reply: 'M4 5h16v11h-9l-4 4v-4H4z', repost: 'M7 21l-3-3l3-3M4 18h13v-5M17 3l3 3l-3 3M20 6H7v5', like: 'M12 20C6 16 4 12.8 4 9.4A4.2 4.2 0 0 1 12 7.4A4.2 4.2 0 0 1 20 9.4C20 12.8 18 16 12 20z',
  stats: 'M5 20v-7M12 20V5M19 20V10', share: 'M12 15V4M8 8l4-4l4 4M5 14v6h14v-6', send: 'M20 4L3 11l7 3l3 7z', up: 'M7 11v9H4v-9zM7 11l4-7c2 0 2.6 1.4 2.2 3l-.7 3H18a2 2 0 0 1 2 2.4l-1.2 6a2 2 0 0 1-2 1.6H7',
};
const ACTIONS = { x: ['reply', 'repost', 'like', 'stats', 'share'], bluesky: ['reply', 'repost', 'like', 'share'], threads: ['like', 'reply', 'repost', 'send'], linkedin: ['up', 'reply', 'repost', 'send'] };

function marked(network, text) {
  const nodes = [];
  let at = 0;
  const words = (part) => part.split(/((?<![\p{L}\p{N}_.@#])[@#][\p{L}\p{N}_.]*[\p{L}\p{N}_])/u).map((piece, index) => index % 2 ? h('a', {}, piece) : piece);
  for (const found of text.matchAll(LINK)) {
    const url = trim(found[0]);
    nodes.push(...words(text.slice(at, found.index)), h('a', {}, network === 'linkedin' ? url : url.replace(/^https?:\/\/(www\.)?/, '')));
    at = found.index + url.length;
  }
  return [...nodes, ...words(text.slice(at))];
}

function shorten(text) {
  const out = [];
  let used = 0;
  for (const line of text.split('\n')) {
    const need = Math.max(1, Math.ceil(line.length / 44));
    if (used + need > 3) {
      const room = (3 - used) * 44 - 8;
      if (room > 12) out.push(line.slice(0, room).replace(/\s+\S*$/, ''));
      return out.join('\n').trimEnd();
    }
    out.push(line);
    used += need;
  }
  return text;
}

// files: [{ src, video, alt }]
export function look({ network, person, handle, text, files = [], limit, dark = matchMedia('(prefers-color-scheme:dark)').matches }) {
  const name = person || handle.replace(/^@/, '') || NAMES[network], sub = network === 'threads' ? 'now' : `${handle} · now`;
  const body = h('p', { class: network === 'linkedin' ? 'li-words' : 'words' });
  const [fits, over] = limit ? cut(network, text, limit) : [text, ''];
  const full = () => body.replaceChildren(...marked(network, fits), ...(over ? [h('mark', {}, over)] : []));
  const brief = network === 'linkedin' && !over ? shorten(text) : text;
  if (brief === text) full();
  else body.replaceChildren(...marked(network, brief), h('button', { type: 'button', onclick: full }, '… more'));
  const pictures = files.length > 0 && h('div', { class: `pics${files.length > 1 ? ' many' : ''}${network === 'linkedin' ? ' li-pics' : ''}` },
    files.map((file) => file.video ? h('video', { src: file.src, controls: true, muted: true, preload: 'metadata', 'aria-label': file.alt || 'Attached video' }) : h('img', { src: file.src, alt: file.alt || 'Attached picture', loading: 'lazy' })));
  const dot = h('span', { class: 'dot', 'aria-hidden': true }, [...name.replace(/^@/, '')][0]?.toUpperCase() || '?');
  const actions = h('div', { class: network === 'linkedin' ? 'acts li' : 'acts', 'aria-hidden': true }, ACTIONS[network].map((key, index) => network === 'linkedin'
    ? h('span', {}, icon(ICONS[key], 20, 1.8), ['Like', 'Comment', 'Repost', 'Send'][index]) : icon(ICONS[key], 20, 1.8)));
  const shell = (...children) => h('article', { class: `look ${network}${dark ? ' dark' : ''}`, 'aria-label': `Preview for ${NAMES[network]}` }, ...children);
  if (network === 'linkedin') return shell(h('div', { class: 'who li' }, dot, h('div', {}, h('div', { class: 'name' }, h('b', {}, name), h('span', {}, 'Your LinkedIn headline')))), body, pictures, actions);
  return shell(h('div', { class: 'who' }, dot, h('div', {}, h('div', { class: 'name' }, h('b', {}, network === 'threads' ? handle.replace(/^@/, '') : name), h('span', {}, sub)), body, pictures, actions)));
}
export const mediaFiles = (items, known = {}) => items.map((item) => ({ alt: item.alt, video: known[item.id]?.kind === 'video', src: `/media/${item.id}/${known[item.id]?.kind === 'video' ? 'clean' : 'thumb'}` }));
