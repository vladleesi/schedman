// The two pages in front of the app: making the first account and signing in.
import { post } from './api.js';
import { h, art, field, point, work } from './ui.js';
import { deviceZone } from './time.js';

export default function draw(root, kind, toasts, enter) {
  const first = kind === 'setup';
  const wrong = h('div', { class: 'box coral', role: 'alert', hidden: true });
  const code = field({ label: 'Setup code', hint: 'A short code that proves this Schedmen is yours.', autocomplete: 'off', autocapitalize: 'characters', spellcheck: 'false', maxlength: 40 });
  const email = field({ label: 'Email', type: 'email', autocomplete: 'username', maxlength: 200 });
  const showing = h('label', { class: 'tick' }, h('input', { type: 'checkbox', onchange: (event) => { password.input.type = event.target.checked ? 'text' : 'password'; } }), 'Show password');
  const password = field({ label: 'Password', type: 'password', hint: first ? 'Use at least 12 characters. Three random words work well.' : null, autocomplete: first ? 'new-password' : 'current-password', maxlength: 200, after: showing });
  const send = async () => {
    wrong.hidden = true;
    const values = { email: email.input.value.trim(), password: password.input.value };
    if (first && !code.input.value.trim()) { code.wrong('Type the setup code.'); code.input.focus(); return; }
    if (!values.email) { email.wrong('Type your email.'); email.input.focus(); return; }
    if (!values.password) { password.wrong('Type your password.'); password.input.focus(); return; }
    try {
      await post(first ? 'setup' : 'sign-in', first ? { ...values, code: code.input.value, zone: deviceZone } : values);
    } catch (error) {
      if (error.kind === 'claimed') { draw(root, 'signed out', toasts, enter); return; }
      if (error.kind === 'wrong' || error.kind === 'locked') {
        wrong.replaceChildren(h('strong', {}, error.kind === 'locked' ? 'Take a break' : error.message), h('div', {}, error.kind === 'locked' ? error.message : error.data.left ? `You have ${error.data.left} ${error.data.left === 1 ? 'try' : 'tries'} left.` : 'You can try again in 15 minutes.'));
        wrong.hidden = false;
        password.input.focus();
        return;
      }
      point(error, { code, email, password });
      return;
    }
    if (first) history.replaceState(null, '', '/welcome');
    await enter();
  };
  const submit = h('button', { type: 'submit', class: 'button main full' }, first ? 'Create my account' : 'Sign in');
  const form = h('form', { class: 'stack', novalidate: true, onsubmit: (event) => { event.preventDefault(); work(submit, send); } },
    h('div', {}, h('h1', { css: { 'font-size': '1.9375rem' } }, first ? 'Create your account' : 'Sign in'), h('p', { css: { 'margin-top': '8px' } }, first ? 'You’re the first person here, so this Schedmen will be yours. Nobody else can sign up after you.' : 'Your scheduled posts keep going out while you’re away.')),
    wrong, first && h('div', {}, code.node, h('details', {}, h('summary', {}, 'Where do I find it?'), h('p', { class: 'small' }, 'Schedmen shows it in the window or log of the computer it runs on, right after it starts for the first time. If someone else installed it for you, ask them for the code.'))),
    email.node, password.node, submit,
    !first && h('details', {}, h('summary', {}, 'I forgot my password'), h('p', { class: 'small' }, 'For your safety, it can only be reset on the computer Schedmen runs on. If that’s not you, ask the person who installed it.')));
  root.replaceChildren(h('main', { class: 'door', id: 'main' },
    h('div', { class: 'shout' }, h('div', { class: 'brand' }, art('logo'), 'Schedmen'), h('p', { class: 'big' }, h('span', { class: 'hide' }, first ? 'Write once. Post everywhere. Relax.' : 'Welcome back!'),
      (first ? ['Write', 'once.', 'Post', 'everywhere.', 'Relax.'] : ['Welcome', 'back!']).map((word) => h('span', { 'aria-hidden': true }, word))), art(first ? 'welcome' : 'hello', { class: first ? 'scene' : 'hello' })),
    h('div', { class: 'card' }, form)), toasts);
  (first ? code : email).input.focus();
}
