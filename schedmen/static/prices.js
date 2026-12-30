import { app } from './app.js';
import { art, h, link, show } from './ui.js';
import { dollars, plural } from './words.js';

export default async function draw({ target }) {
  const { plain, link: linked, alt } = app.me.money, out = h('div', { class: 'box', role: 'status' });
  const slide = (id, words, value, max) => { const shown = h('strong', {}, String(value)), input = h('input', { type: 'range', id, min: 0, max, value, oninput: () => { shown.textContent = input.value; count(); } }); return { input, shown, node: h('div', {}, h('label', { for: id, class: 'row' }, h('span', { class: 'fill' }, words), shown), input) }; };
  const posts = slide('pw', 'Posts on X each week', 5, 50), links = slide('lw', 'How many have a link', 2, 5);
  function count() {
    const all = +posts.input.value;
    links.input.max = all;
    links.shown.textContent = links.input.value;
    const some = Math.min(all, +links.input.value), month = (value) => Math.round(value * 52 / 12);
    const total = month(some) * linked + month(all - some) * plain;
    out.replaceChildren(h('span', { class: 'big', css: { 'font-size': '2.125rem' } }, `About $${(total / 1e6).toFixed(2)}`), ' a month', h('p', { class: 'soft' }, `${plural(month(some), 'post')} with a link and ${plural(month(all - some), 'post')} without.`));
  }
  count();
  const row = (title, words, price) => h('tr', {}, h('td', {}, h('strong', {}, title), h('div', { class: 'soft small' }, words)), h('td', {}, dollars(price)));
  show(target, h('div', { class: 'head' }, h('div', { css: { flex: '1 1 340px' } }, h('h1', {}, 'What X charges'), h('p', {}, 'X charges for every post an app sends. You pay X directly, and Schedmen adds nothing on top. Bluesky, Threads and LinkedIn list no fee for posting.')), art('prices', { width: 200 })),
    h('div', { class: 'grid' }, h('section', { class: 'card' }, h('h2', { id: 'p1', css: { 'margin-bottom': '12px' } }, 'Price for one post'), h('table', { class: 'price', 'aria-labelledby': 'p1' }, h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'What you post'), h('th', { scope: 'col', class: 'num' }, 'X charges'))), h('tbody', {}, row('Post without a link', 'Text, pictures or video', plain), row('Post with a link', 'One link or several, the price is the same', linked), row('A picture description', 'Added for each picture you describe', alt))),
      h('p', { class: 'box lime', css: { 'margin-top': '14px' } }, h('strong', {}, 'To save money, '), 'leave the link out on X only. The other networks can keep it.')),
    h('section', { class: 'card stack' }, h('h2', {}, 'What would I pay?'), posts.node, links.node, out),
    h('section', { class: 'card stack' }, h('h2', {}, 'How paying works'), h('ol', { class: 'numbers' }, h('li', {}, h('strong', {}, 'Add credit on the X website. '), 'In X’s Developer Console, with your card. Schedmen never sees it.'), h('li', {}, h('strong', {}, 'Set a limit there too. '), 'X then stops charging when you reach it.'), h('li', {}, h('strong', {}, 'We show the price before you post. '), 'And we stop posting to X when you reach your limit in Schedmen.')),
      h('div', { class: 'row' }, link('https://console.x.com', 'Open X’s console', { class: 'button main', target: '_blank', rel: 'noopener noreferrer' }), link('/settings#limit', 'Change my limit', { class: 'button' })))),
    h('p', { class: 'soft', css: { 'margin-top': '22px' } }, 'Prices are in US dollars, checked on December 29, 2026. X can change them, so its console always has the last word.'));
  return { profile: () => {} };
}
