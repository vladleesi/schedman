// Small building blocks. Text always goes in as text nodes; the page never parses HTML from a string.
const SVG = 'http://www.w3.org/2000/svg';
let counter = 0;
const newId = () => `i${++counter}`;

function build(node, props, children) {
  const late = {};
  for (const [name, value] of Object.entries(props || {})) {
    if (value === undefined || value === null) continue;
    if (name === 'css') for (const [key, part] of Object.entries(value)) node.style.setProperty(key, part);
    else if (name.startsWith('on')) node.addEventListener(name.slice(2), value);
    else if (['value', 'checked', 'indeterminate'].includes(name)) late[name] = value;
    else if (name.startsWith('aria-')) node.setAttribute(name, String(value));
    else if (value !== false) node.setAttribute(name, value === true ? '' : value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false && child !== ''));
  Object.assign(node, late);
  return node;
}
export const h = (tag, props, ...children) => build(document.createElement(tag), props, children);
export const s = (tag, props, ...children) => build(document.createElementNS(SVG, tag), props, children);
export const art = (name, props) => h('img', { src: new URL(`art/${name}.svg`, import.meta.url).href, alt: '', ...props });
export const icon = (path, size = 22, width = 2.4) => s('svg', { width: size, height: size, viewBox: '0 0 24 24', 'aria-hidden': true },
  s('path', { d: path, fill: 'none', stroke: 'currentColor', 'stroke-width': width, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' }));

const REST = 'M16 18.5Q12.3 18.2 10.1 17.7M16 18.5Q20.8 18.2 23.8 18.5', SMILE = 'M16 18.5Q12.3 19.1 11.1 15.1M16 18.5Q20.7 19.1 22.3 13.9';
const FROWN = 'M16 18.5Q12.5 16.9 10.4 20.6M16 18.5Q20.2 16.9 22.8 22.4', CROOKED = 'M16 18.5Q12.6 18.5 10.6 21.0M16 18.5Q20.2 18.5 22.8 14.6', OPEN = 'M13 11.6v2M19 11.6v2';
const FACES = {
  scheduled: ['#7FD3FF', OPEN, REST], preparing: ['#C9B8FF', OPEN, REST], publishing: ['#C9B8FF', 'M13.8 10v2M18.6 10v2', SMILE],
  published: ['#B9F03C', 'M11.6 11.6q1.7 -2.6 3.4 0M17 11.6q1.7 -2.6 3.4 0', SMILE], unconfirmed: ['#FFCB3D', 'M12.6 12.4v1.4M18.4 9.6v2.6', CROOKED],
  failed: ['#FF6B4A', 'M11 10.4l3 3M14 10.4l-3 3M18 10.4l3 3M21 10.4l-3 3', FROWN], blocked: ['#FF9CC8', 'M11 10.4l3 1.6l-3 1.6M21 10.4l-3 1.6l3 1.6', REST],
  paused: ['#D5CFE2', 'M11 12.4q1.7 1.8 3.4 0M17.6 12.4q1.7 1.8 3.4 0', REST], expired: ['#D5CFE2', OPEN, FROWN], retry: ['#C9B8FF', 'M11.4 11.6v2M17.4 11.6v2', CROOKED],
  late: ['#FFCB3D', 'M11.4 9.8l3.2 1.4M20.6 9.8l-3.2 1.4M13.4 13v1.4M18.6 13v1.4', REST], cancelled: ['#D5CFE2', 'M11 12.2h3.2M17.8 12.2h3.2', FROWN], draft: ['#FFFFFC', OPEN, SMILE],
};
export function face(state, size = 40) {
  const [fill, eyes, hands] = FACES[state] || FACES.draft;
  const line = (d, width, more) => s('path', { d, fill: 'none', stroke: '#1A1425', 'stroke-width': width, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', ...more });
  return s('svg', { class: 'face', width: size, height: size, viewBox: '0 0 32 32', 'aria-hidden': true },
    line('M8.6 27.4L6.6 30.6M23.4 27.4L25.4 30.6M16 6.6V3.4M14.6 3h2.8', 2.4),
    line('M3.6 10.2A5.4 5.4 0 0 1 12.4 4Z', 2.1, { fill }), line('M28.4 10.2A5.4 5.4 0 0 0 19.6 4Z', 2.1, { fill }),
    s('circle', { cx: 16, cy: 18.5, r: 11.6, fill, stroke: '#1A1425', 'stroke-width': 2.4 }), line(eyes, 2), line(hands, 2.7));
}

export const spinner = () => h('span', { class: 'spin', 'aria-hidden': true });

// Runs a button's action once at a time. The button keeps its size and place while it works.
export async function work(button, action) {
  if (button.getAttribute('aria-disabled') === 'true') return undefined;
  const wait = spinner();
  button.setAttribute('aria-disabled', 'true');
  button.classList.add('busy');
  const timer = setTimeout(() => button.prepend(wait), 150);
  try {
    return await action();
  } catch (error) {
    complain(error);
    return undefined;
  } finally {
    clearTimeout(timer);
    wait.remove();
    button.removeAttribute('aria-disabled');
    button.classList.remove('busy');
  }
}
const pressable = (base) => (label, action, { class: more = '', ...props } = {}) =>
  h('button', { type: 'button', class: `${base} ${more}`.trim(), ...props, onclick: (event) => work(event.currentTarget, () => action(event)) }, label);
export const button = pressable('button');
export const textButton = pressable('text');
export const mainButton = pressable('button main');
// The same width as in app.css. It grows with the reader's text size.
export const slim = () => matchMedia('(max-width:56.1875em)').matches;
export const link = (href, label, props) => h('a', { href, ...props }, label);

// Messages. Good news leaves by itself; problems stay until they are closed.
const calm = h('div', { class: 'stack', role: 'status' }), urgent = h('div', { class: 'stack', role: 'alert' });
export const toasts = h('div', { class: 'toasts' }, urgent, calm);
export function toast(words, { undo, bad = false, seconds = undo ? 10 : 5, label = 'Undo' } = {}) {
  let timer;
  const close = () => { clearTimeout(timer); box.remove(); };
  const box = h('div', { class: bad ? 'toast coral' : 'toast' }, face(bad ? 'failed' : 'published', 30), h('span', {}, words),
    undo && textButton(label, async () => { await undo(); close(); }), bad && textButton('Close', close, { 'aria-label': 'Close this message' }));
  const start = () => { clearTimeout(timer); if (!bad) timer = setTimeout(close, seconds * 1000); };
  box.addEventListener('focusin', () => clearTimeout(timer));
  box.addEventListener('focusout', start);
  box.addEventListener('pointerenter', () => clearTimeout(timer));
  box.addEventListener('pointerleave', start);
  (bad ? urgent : calm).replaceChildren(box);
  start();
  return close;
}
// Leaving a page cancels what it still asks for. Nobody needs to hear about that.
export const cancelled = (error) => error?.name === 'AbortError';
export const complain = (error) => {
  if (cancelled(error)) return;
  if (!(error instanceof Error) || error.status === undefined) console.error(error);
  if (['setup', 'signed out'].includes(error.kind)) return;
  toast(error.status === undefined ? 'Something went wrong on this page. Reload it.' : error.message, { bad: true });
};

// A question that waits for an answer. Focus moves in, stays in and returns; Esc means "no".
export function ask({ title, text, yes, no = 'Go back', careful = false, action, extra, wide }) {
  return new Promise((resolve) => {
    const id = newId(), problem = h('p', { class: 'bad', role: 'alert' });
    let answer = false;
    const agree = h('button', { type: 'button', class: careful ? 'button careful' : 'button main', onclick: () => work(agree, async () => {
      problem.textContent = '';
      try { answer = action ? (await action()) ?? true : true; if (answer !== 'stay') box.close(); } catch (error) { if (!error.status && error.status !== 0) throw error; problem.textContent = error.message; }
    }) }, yes);
    const decline = h('button', { type: 'button', class: careful ? 'button main' : 'button', onclick: () => box.close() }, no);
    const box = h('dialog', { 'aria-labelledby': id, class: wide ? 'wide' : null, onclose: () => { box.remove(); resolve(answer === 'stay' ? false : answer); } },
      h('h2', { id }, title), text && h('p', { css: { 'margin-top': '10px' } }, text), extra, problem,
      h('div', { class: 'row' }, careful ? [decline, yes && agree] : [yes && agree, decline]));
    document.body.append(box);
    box.showModal();
    (box.querySelector('input,select') || (careful ? decline : agree)).focus();
  });
}

// A labelled field with its help and its error tied to it for screen readers.
export function field({ label, hint, tag = 'input', options, id = newId(), after, ...props }) {
  const help = hint && h('span', { class: 'soft', id: id + 'h' }, hint);
  const problem = h('p', { class: 'bad small', id: id + 'e', role: 'alert' });
  const input = h(options ? 'select' : tag, { id, type: options || tag !== 'input' ? null : 'text', 'aria-describedby': [help && id + 'h', id + 'e'].filter(Boolean).join(' '), ...props },
    (options || []).map(([value, words]) => h('option', { value }, words)));
  if (options && props.value !== undefined) input.value = props.value;
  const wrong = (words = '') => {
    problem.textContent = words;
    if (words) input.setAttribute('aria-invalid', 'true'); else input.removeAttribute('aria-invalid');
  };
  input.addEventListener('input', () => problem.textContent && wrong());
  return { input, wrong, node: h('div', {}, h('label', { class: 'field', for: id }, label, help), input, after, problem) };
}
// Shows a server's answer next to the field it is about, or as a message when it fits none.
export function point(error, fields) {
  const target = fields[error.kind];
  if (!target) throw error;
  target.wrong(error.message);
  target.input.focus();
}

export function segments(label, choices, value, pick, { class: kind = 'switch' } = {}) {
  const group = h('div', { class: kind, role: 'group', 'aria-label': label });
  const draw = (now) => group.replaceChildren(...choices.map(([key, words]) => h('button', {
    type: 'button', 'aria-pressed': key === now, 'data-key': `${label}-${key}`, onclick: () => { draw(key); group.querySelector('[aria-pressed=true]').focus(); pick(key); },
  }, words)));
  draw(value);
  return group;
}

export const empty = (picture, title, words, action) => h('div', { class: 'none' }, art(picture),
  h('div', { class: 'stack' }, h('div', {}, h('h3', {}, title), words && h('p', {}, words)), action && h('div', {}, action)));

// Replaces what is shown without losing the reader's place: focus and scroll stay where they were.
export function show(target, ...nodes) {
  const active = target.contains(document.activeElement) ? document.activeElement : null;
  const key = active && (active.dataset.key || active.id), top = window.scrollY;
  target.replaceChildren(...nodes.flat(Infinity).filter(Boolean));
  if (key) (target.querySelector(`[data-key="${CSS.escape(key)}"]`) || document.getElementById(key))?.focus({ preventScroll: true });
  if (window.scrollY !== top) window.scrollTo(0, top);
}

// Nothing for 300 ms, then grey shapes, and an honest word after ten seconds.
export async function waiting(target, words, promise) {
  const note = h('p', { class: 'soft', role: 'status' }, words);
  const shapes = [setTimeout(() => target.replaceChildren(note, h('div', { class: 'grid', 'aria-hidden': true },
    [1, 2, 3].map(() => h('div', { class: 'card' }, h('div', { class: 'ghost' }), h('div', { class: 'ghost' }), h('div', { class: 'ghost' }))))), 300),
  setTimeout(() => { note.textContent = words + '. This is taking longer than usual.'; }, 10000)];
  try { return await promise; } finally { shapes.forEach(clearTimeout); }
}
