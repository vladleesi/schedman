import { art, h, link, show } from './ui.js';

const CARDS = [['bluesky', 'Bluesky', 'You need your Bluesky name and an app password from its settings.', 'sky', 'Easiest', 'bluesky'], ['x', 'X', 'Some setup. X charges $0.015 a post, or $0.20 with a link.', 'lav', '', 'setup-x'], ['threads', 'Threads', 'Takes some setup the first time.', 'pink', '', 'setup-threads'], ['linkedin', 'LinkedIn', 'Takes some setup the first time. Posts as you, not as a company.', 'lime', '', 'setup-linkedin']];

export default async function draw({ target }) {
  show(target, h('div', { class: 'head' }, art('first', { width: 150 }), h('div', { css: { flex: '1 1 300px' } }, h('h1', {}, 'Link your first account'), h('p', {}, 'Pick where you want to post. You can add the others later. New to this? Start with Bluesky.'))),
    h('div', { class: 'grid even' }, CARDS.map(([key, name, words, tone, tag, picture]) => h('section', { class: `card need ${tone}` }, art(picture, { height: 130, css: { margin: '0 auto' } }), h('div', {}, h('h2', {}, name), tag && h('span', { class: 'pill' }, tag), h('p', { css: { 'margin-top': '6px' } }, words)), link(`/link?network=${key}`, `Link ${name}`, { class: 'button' })))),
    h('details', { css: { margin: '26px 0 6px' } }, h('summary', {}, 'What does “some setup” mean?'), h('p', {}, 'X, Threads and LinkedIn only let apps post for you if you register the app with them. You do that once, on their website, and copy two codes into Schedmen. We show you where to click.')),
    link('/write', 'Skip this and write a draft', { class: 'text' }));
  return { profile: () => {} };
}
