// Linking an account in four steps: choose, sign in at the network, we check it, you confirm it's the right one.
import { get, post } from './api.js';
import { app } from './app.js';
import { art, button, face, field, h, link, mainButton, point, show, textButton, toast } from './ui.js';
import { NAMES, networks } from './words.js';

const ABOUT = {
  bluesky: { group: 'Free, ready in minutes', tag: 'Free', cost: 'Free.', need: ['Your Bluesky name', 'An app password: in Bluesky, open Settings, then Privacy and security, then App passwords'], know: 'The easiest one to start with. An app password can post, but it can’t change your real password. You can delete it in Bluesky at any time.' },
  threads: { group: 'Free, set up once', tag: 'Free', cost: 'Free, up to 250 posts a day.', need: ['A public Threads account', 'Two codes from the Meta website'], know: 'Until Meta approves your app, only people you invite can link.' },
  linkedin: { group: 'Free, set up once', tag: 'Free', cost: 'Free.', need: ['A LinkedIn account', 'Two codes from the LinkedIn website'], know: 'Posts as you, not as a company page.' },
  x: { group: 'Costs money', tag: 'From $0.015 a post', cost: '$0.015 for each post, or $0.20 if it has a link. A picture description adds $0.005. You pay X directly.', need: ['An X account', 'Two codes from the X website', 'Credit on your X developer account'], know: 'We show the price before you post, and stop at your monthly limit.' },
};
const PROBLEM = {
  no: (name) => ['Nothing was linked', `You stopped on the ${name} page. That’s fine.`, 'permission'], scope: (name) => [`${name} needs one more yes`, `Permission to post was switched off, so we didn’t link the account. Try again, and on the ${name} page leave every switch on.`, 'permission'],
  late: () => ['That took a while', 'For your safety, the sign-in ran out. Start it again.', 'permission'], codes: (name) => [`${name} doesn’t accept your codes`, 'One of the two is wrong or was replaced. Copy both again in Settings.', 'address'],
  setup: (name) => [`${name} isn’t set up yet`, 'Add its two codes in Settings first.', 'address'], down: (name) => [`${name} isn’t working right now`, 'It’s not your fault, and there’s nothing to fix. Try again in a few minutes.', 'permission'],
};

const strip = (at) => h('ol', { class: 'strip', 'aria-label': 'Progress' }, ['Choose', 'Sign in', 'Check', 'Confirm'].map((words, index) => h('li', { class: index < at ? 'did' : null, 'aria-current': index === at ? 'step' : null }, h('b', { 'aria-hidden': true }, index < at ? '✓' : String(index + 1)), words, index < at && h('span', { class: 'hide' }, ', done'))));
const promises = (name) => h('aside', { class: 'narrow stack' }, h('h3', {}, 'If you say yes, Schedmen can'), h('ul', { class: 'stack' }, ['See your name', 'Post what you schedule'].map((words) => h('li', { class: 'row' }, face('published', 34), words))), h('h3', {}, 'Schedmen will never'), h('ul', { class: 'stack' }, ['Read your messages', 'Like, follow or reply for you'].map((words) => h('li', { class: 'row' }, face('failed', 34), words))),
  h('p', { class: 'soft' }, name ? `You can undo this at any time, here or on ${name}.` : 'You can undo this at any time.'));
const head = () => h('div', { class: 'head' }, h('h1', {}, 'Link an account'), link('/accounts', 'Cancel', { class: 'text push' }));

export default async function draw({ target, query, alive }) {
  const network = NAMES[query.get('network')] ? query.get('network') : '', account = app.me.accounts.find((item) => item.id === query.get('account')), pending = query.get('pending'), problem = query.get('problem');
  if (pending) return confirm(target, pending, alive);
  if (problem) return trouble(target, problem, network);
  let picked = network || 'bluesky', search = '';
  const start = async (extra = {}) => {
    const answer = await post('link', { network: picked, profile: account?.profile || app.profile.id, ...(account && account.network === picked ? { account: account.id } : {}), ...extra });
    if (answer.go) { location.href = answer.go; return new Promise(() => {}); }
    return app.go(`/link?pending=${answer.pending}`, { replace: true });
  };
  const body = (key) => {
    const about = ABOUT[key], name = NAMES[key], ready = app.me.networks[key].ready, practice = app.me.practice;
    const user = field({ label: practice ? 'A made-up name' : 'Your Bluesky name', hint: practice ? 'Practice mode never signs in anywhere.' : 'For example, name.bsky.social', maxlength: 253, autocomplete: 'off', autocapitalize: 'none', spellcheck: 'false', value: account?.network === key ? account.handle.replace(/^@/, '') : '' });
    const secret = field({ label: 'App password', hint: 'It looks like abcd-efgh-ijkl-mnop. Not your real password.', type: 'password', autocomplete: 'off', maxlength: 40 });
    const form = practice || key === 'bluesky';
    const act = !ready ? h('div', {}, link(`/settings?setup=${key}`, `Set up ${name}`, { class: 'button main full' }), h('p', { class: 'soft small', css: { 'margin-top': '10px' } }, 'We’ll show you where to click on their website. You do this once.'))
      : h('div', {}, mainButton(form ? 'Check it' : `Continue to ${name}`, async () => {
        if (!form) return start();
        if (!user.input.value.trim()) { user.wrong('Type the name.'); user.input.focus(); return undefined; }
        try { return await start({ name: user.input.value, ...(practice ? {} : { password: secret.input.value }) }); } catch (error) { point(error, { password: secret, wrong: secret, name: user }); return undefined; }
      }, { class: 'full' }), h('p', { class: 'soft small', css: { 'margin-top': '10px' } }, form ? 'We check it with the network, then you confirm it’s the right account.' : `Next, ${name} opens and asks if it’s OK. Then you come back here. We never see your password.`),
      !form && h('details', {}, h('summary', {}, `${name} shows an error page?`), h('p', {}, `${name} may not know how to send you back here. Copy this address and paste it into your app on their website, in the box called “Redirect URI” or “Callback URL”. Then try again.`), h('p', { class: 'code' }, `${location.origin}/link/${key}`), textButton('Copy the address', async () => { await navigator.clipboard.writeText(`${location.origin}/link/${key}`); toast('Copied'); })));
    return h('div', { class: 'stack inside' }, h('p', {}, h('strong', {}, 'What it costs. '), about.cost, key === 'x' && [' ', link('/x-prices', 'See what I’d pay')]), h('div', {}, h('strong', {}, 'What you need'), h('ol', { class: 'numbers' }, about.need.map((words) => h('li', {}, words)))), h('p', {}, h('strong', {}, 'Good to know. '), about.know), form && ready && [user.node, !practice && secret.node], act);
  };
  const groups = h('div', { class: 'stack' }), count = h('p', { class: 'soft', role: 'status' });
  const drawGroups = () => {
    const wanted = search.trim().toLowerCase(), hits = Object.keys(ABOUT).filter((key) => NAMES[key].toLowerCase().includes(wanted) || (key === 'x' && 'twitter'.includes(wanted)));
    count.textContent = wanted ? hits.length ? `${networks(hits.length)} found.` : 'Nothing found. Look at the question at the bottom.' : `${networks(hits.length)}. Pick one to see what it costs and what you need.`;
    show(groups, [...new Set(hits.map((key) => ABOUT[key].group))].map((group) => h('fieldset', {}, h('legend', { class: 'field', css: { 'margin-bottom': '8px' } }, group), h('div', { class: 'options' }, hits.filter((key) => ABOUT[key].group === group).map((key) => h('div', { class: key === picked ? 'on' : null }, h('label', { class: 'option' }, h('input', { type: 'radio', name: 'net', 'data-key': `n-${key}`, checked: key === picked, onchange: () => { picked = key; drawGroups(); } }), h('span', { class: 'fill' }, h('strong', {}, NAMES[key]), h('span', { class: 'soft' }, 'Text, pictures, video')), h('span', { class: `tag${key === 'x' ? ' paid' : ''}` }, ABOUT[key].tag)), key === picked && body(key)))))));
  };
  drawGroups();
  const find = field({ label: 'Find a network', type: 'search', maxlength: 60, oninput: (event) => { search = event.target.value; drawGroups(); } });
  show(target, head(), strip(0), h('div', { class: 'two' }, h('section', { class: 'card broad stack' }, h('h2', { css: { 'font-size': '2.125rem' } }, account ? `Sign in to ${NAMES[account.network]} again` : 'Where do you want to post?'), account ? h('p', {}, `Sign in as ${account.handle}, so its posts can go out.`) : [find.node, count], groups,
    h('details', {}, h('summary', {}, 'Why can’t I find another network?'), h('ul', { class: 'stack' }, h('li', {}, 'This version posts to X, Bluesky, Threads and LinkedIn. Mastodon, Telegram, Discord, Tumblr, Facebook, Instagram, TikTok, YouTube, Pinterest, Google Business, Snapchat and Farcaster aren’t in it.'), h('li', {}, h('strong', {}, 'WhatsApp Channels. '), 'There’s no official way for apps to post.'), h('li', {}, h('strong', {}, 'Personal Facebook profiles. '), 'Facebook only lets apps post to pages.')))), promises()));
  return { profile: () => {} };
}

function trouble(target, kind, network) {
  const name = NAMES[network] || 'The network', [title, words, picture] = (PROBLEM[kind] || PROBLEM.down)(name), settings = kind === 'codes' || kind === 'setup';
  show(target, head(), h('section', { class: 'card done', css: { margin: '0 auto' }, role: 'alert' }, art(picture), h('h2', { css: { 'font-size': '1.875rem' } }, title), h('p', {}, words), h('div', { class: 'row' }, settings && link(`/settings?setup=${network}`, 'Open settings', { class: 'button main' }), link(`/link${network ? `?network=${network}` : ''}`, 'Try again', { class: settings ? 'button' : 'button main' }), link('/accounts', 'Not now', { class: 'button' }))));
  return { profile: () => {} };
}

async function confirm(target, ticket, alive) {
  let found;
  show(target, head(), strip(2), h('p', { class: 'row', role: 'status' }, face('publishing', 40), 'Just a moment. We’re checking your account.'));
  try { found = await get(`link/${encodeURIComponent(ticket)}`); } catch (error) { if (error.status === 0) throw error; return trouble(target, 'late', ''); }
  if (!alive()) return {};
  const name = NAMES[found.network], open = app.me.profiles.filter((item) => !item.hidden), to = field({ label: 'Use it to post as', options: open.map((item) => [item.id, item.name]), value: found.profile });
  const same = () => found.linked.find((item) => item.profile === to.input.value && item.health === 'ok'), elsewhere = () => found.linked.filter((item) => item.profile !== to.input.value && item.health !== 'unlinked');
  const note = h('div', { role: 'status' }), draw = () => show(note, elsewhere().length && h('div', { class: 'box sun' }, h('strong', {}, `${found.handle} is also in ${elsewhere().map((item) => item.name).join(', ')}. `), 'Both profiles will post to the same account.'), same() && h('div', { class: 'box' }, h('strong', {}, `You already linked ${found.handle}. `), 'It works fine. Linking again only renews the access.'));
  to.input.addEventListener('change', draw);
  draw();
  const finish = async () => {
    const answer = await post('link/confirm', { pending: ticket, profile: to.input.value });
    localStorage.setItem('profile', to.input.value);
    await app.reload();
    if (answer.held) { toast(`${found.handle} is linked`); return app.go(`/accounts?fix=${answer.account}`, { replace: true }); }
    history.replaceState(null, '', '/link');
    show(target, head(), strip(4), h('section', { class: 'card lime done', id: 'linked', tabindex: -1, css: { margin: '0 auto' } }, art('done'), h('h2', {}, `${found.handle} is linked`), h('p', {}, `You can now post to it.${found.network === 'x' ? ' We’ll show what X charges before each post.' : ''}`), h('div', { class: 'row' }, link('/write', 'Write a post', { class: 'button main' }), link('/link', 'Link another account', { class: 'button' }))));
    document.getElementById('linked').focus();
    return undefined;
  };
  const again = () => app.go(`/link?network=${found.network}${found.account ? `&account=${found.account}` : ''}`, { replace: true });
  show(target, head(), strip(3), h('div', { class: 'two' }, h('section', { class: 'card broad stack', id: 'confirm' }, h('h2', { css: { 'font-size': '2.125rem' } }, found.other ? 'That’s another account' : 'Is this your account?'),
    found.other && h('div', { class: 'box sun' }, `You signed in as `, h('strong', {}, found.handle), `. The posts on hold are for `, h('strong', {}, found.expected), '. Posts never move by themselves.'), h('div', { class: 'row person' }, h('span', { class: 'dot', 'aria-hidden': true }, [...found.name.replace(/^@/, '')][0]?.toUpperCase() || '?'), h('div', {}, h('strong', {}, found.handle), h('div', { class: 'soft' }, `${found.name === found.handle.slice(1) ? '' : found.name + ' '}on ${name}`))), to.node, note,
    h('div', { class: 'row' }, found.other ? [button(`Sign in as ${found.expected}`, again, { class: 'main' }), button(`Link ${found.handle} too`, finish)] : [mainButton(`Link ${found.handle}`, finish), button('No, use another one', again)])), promises(name)));
  return { profile: () => {} };
}
