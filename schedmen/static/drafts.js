import { get, post } from './api.js';
import { app, live } from './app.js';
import { copyPost } from './posts.js';
import { button, empty, field, h, link, mainButton, show, slim, textButton, toast } from './ui.js';
import { NAMES, list } from './words.js';
import { clock, dayWord, wall } from './time.js';

const said = (at) => { const day = dayWord(wall(at, app.zone).slice(0, 10), app.zone); return `${day[0].toUpperCase() + day.slice(1)}, ${clock(at, app.zone)}`; };

// Marks the words of `text` that `other` doesn't have in the same order.
function differences(text, other) {
  const a = text.split(/(\s+)/), b = other.split(/(\s+)/);
  if (a.length * b.length > 4e6) return [text];
  const table = Array.from({ length: a.length + 1 }, () => new Uint16Array(b.length + 1));
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
  const out = [];
  let i = 0, j = 0, run = '';
  const flush = () => { if (run) out.push(run.trim() ? h('mark', {}, run) : run); run = ''; };
  while (i < a.length) {
    if (j < b.length && a[i] === b[j]) { flush(); out.push(a[i]); i++; j++; } else if (j < b.length && table[i + 1][j] < table[i][j + 1]) j++; else run += a[i++];
  }
  flush();
  return out;
}

export default async function draw(context) {
  const { target, query } = context;
  const pages = { items: [], more: false };
  let search = '', chosen = query.get('id') || '', timer;
  const read = (offset) => get('drafts', { profile: app.profile.id, q: search, offset });
  const load = async () => { const data = await read(0); while (data.items.length < pages.items.length && data.more) { const next = await read(data.items.length); data.items.push(...next.items); data.more = next.more; } Object.assign(pages, data); return data; };
  const names = (body) => body.to.map((id) => app.me.accounts.find((item) => item.id === id)).filter(Boolean).map((item) => NAMES[item.network]);
  const remove = async (item) => {
    await post('draft/delete', { id: item.id });
    if (chosen === item.id) chosen = '';
    await screen.refresh();
    document.getElementById('find')?.focus({ preventScroll: true });
    toast('Draft deleted', { undo: async () => { await post('draft/undo', { id: item.id }); chosen = item.id; await screen.refresh(); } });
  };
  const version = (title, body, against, when, keep) => h('div', {}, h('h3', {}, title), h('span', { class: 'soft small' }, said(when)), h('p', {}, differences(body.text, against.text)),
    Object.entries(body.own).filter(([, own]) => 'text' in own).map(([id, own]) => { const account = app.me.accounts.find((item) => item.id === id), theirs = against.own[id]; return h('p', { class: 'small' }, h('strong', {}, `${NAMES[account?.network] || 'One network'}: `), theirs && 'text' in theirs ? differences(own.text, theirs.text) : h('mark', {}, own.text)); }),
    h('p', { class: 'small soft' }, `${body.media.length ? `${body.media.length} attached. ` : ''}${names(body).length ? `For ${list(names(body))}.` : 'No network chosen.'}`), button('Keep this version', keep));
  const screen = await live(context, 'Getting your drafts', load, () => {
    const item = pages.items.find((row) => row.id === chosen) || (!slim() ? pages.items.find((row) => row.other) || pages.items[0] : null);
    const settle = (keep) => async () => { await post('draft/keep', { id: item.id, keep }); toast(keep === 'both' ? 'Both kept as two drafts' : 'Kept'); await screen.refresh(); };
    const find = field({ label: 'Search your drafts', type: 'search', id: 'find', value: search, maxlength: 200, oninput: (event) => { search = event.target.value; clearTimeout(timer); timer = setTimeout(() => { pages.items = []; screen.refresh(); }, 250); } });
    show(target, h('div', { class: 'two' }, h('section', { class: 'narrow stack', 'aria-label': 'Drafts' }, h('h1', {}, 'Drafts'), find.node,
      pages.items.map((row) => h('div', { class: `card draft${row === item ? ' on' : ''}` }, h('button', { type: 'button', 'data-key': `d-${row.id}`, 'aria-pressed': row === item, onclick: () => { chosen = row.id; screen.paint(); if (slim()) document.getElementById('open-draft')?.scrollIntoView({ block: 'center' }); } }, h('strong', {}, row.title || (row.body.media.length ? 'A picture without text' : 'Empty draft')), h('span', {}, row.body.text)), h('div', { class: 'row' }, h('span', { class: 'soft small fill' }, row.other ? 'Two versions' : said(row.updated)),
        textButton('Copy', () => copyPost(row.id), { 'aria-label': `Copy ${row.title}` }), textButton('Delete', () => remove(row), { 'aria-label': `Delete ${row.title}` })))),
      pages.more && button('Show more', async () => { const next = await read(pages.items.length); pages.items.push(...next.items); pages.more = next.more; screen.paint(); }),
      !pages.items.length && (search ? empty('drafts', `No draft has “${search}” in it`, 'Try a shorter word.', textButton('Clear the search', () => { search = ''; return screen.refresh(); })) : empty('drafts', 'No drafts yet', 'Anything you start writing is saved here.', link('/write', 'Write something', { class: 'button main' })))),
    item && h('section', { class: 'broad', 'aria-label': 'Selected draft', id: 'open-draft' }, h('div', { class: 'card' }, item.other ? [h('h2', {}, 'Which version do you want?'), h('p', { css: { 'margin-top': '10px' } }, 'This draft was changed in two places. We kept both. The marked words are what’s different.'),
      h('div', { class: 'versions' }, version(`From ${item.device}`, item.body, item.other.body, item.updated, settle('saved')), version(`From ${item.other.device}`, item.other.body, item.body, item.other.at, settle('other'))), textButton('Keep both', settle('both'))]
      : [h('h2', {}, item.title || 'Empty draft'), h('p', { css: { margin: '14px 0', 'white-space': 'pre-wrap', 'overflow-wrap': 'anywhere' } }, item.body.text || 'Nothing written yet.'), h('p', { class: 'soft', css: { 'margin-bottom': '18px' } }, names(item.body).length ? `For ${list(names(item.body))}` : 'No network chosen yet'), mainButton('Continue writing', () => app.go(`/write?id=${item.id}`))]))));
  });
  return { refresh: screen.refresh, leave: () => clearTimeout(timer), profile: () => { chosen = ''; pages.items = []; return screen.refresh(); } };
}
