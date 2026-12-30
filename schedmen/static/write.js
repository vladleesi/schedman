// Writing a post: the text, where it goes, how it looks, and when.
import { get, post, put, newKey, ApiError } from './api.js';
import { app, open as openPage } from './app.js';
import { which } from './calendar.js';
import { art, ask, button, face, field, h, link, mainButton, segments, show, spinner, textButton, toast, waiting } from './ui.js';
import { NAMES, dollars, lateOptions, list, rehearsal, networks, plural, size } from './words.js';
import { badLink, count, hasLink } from './rules.js';
import { city, clock, dayName, dayWord, instant, instants, now, plusDays, today, wall, whenWords, zones } from './time.js';
import { look, mediaFiles } from './look.js';

const LEFT = ['publishing', 'published', 'unconfirmed'];
const blank = () => ({ text: '', media: [], own: {}, to: [], when: { mode: 'pick', local: '', zone: '', fold: null, late: '' }, split: false, at: {} });

export default async function draw({ target, query, alive }) {
  const doc = { id: query.get('id') || '', revision: 0, profile: app.profile.id, planned: false, body: blank(), files: {}, parts: [] };
  if (doc.id) {
    const found = await waiting(target, 'Opening your post', get(`post/${doc.id}`));
    if (!alive()) return {};
    if (found.other) { app.go(`/drafts?id=${doc.id}`, { replace: true }); return {}; }
    Object.assign(doc, { revision: found.revision, profile: found.profile, planned: found.state === 'planned', body: { ...blank(), ...found.body }, files: Object.fromEntries(found.media.map((item) => [item.id, item])), parts: found.parts });
    if (doc.profile !== app.profile.id && app.me.profiles.some((item) => item.id === doc.profile && !item.hidden)) { localStorage.setItem('profile', doc.profile); await app.reload(); }
  }
  const owner = app.me.profiles.find((item) => item.id === doc.profile), zone = owner.zone;
  const known = app.me.accounts.filter((item) => item.profile === doc.profile), accounts = known.filter((item) => item.health !== 'unlinked' || doc.body.to.includes(item.id));
  const byId = (id) => accounts.find((item) => item.id === id), rule = (account) => app.me.networks[account.network];
  const name = (account) => accounts.filter((item) => item.network === account.network).length > 1 ? `${NAMES[account.network]} (${account.handle})` : NAMES[account.network];
  const gone = (id) => { const part = doc.parts.find((item) => item.account === id); return doc.planned && part && LEFT.includes(part.state) ? part : null; };
  const { body } = doc;
  body.to = body.to.filter(byId);
  // “Change it” on a part that failed means it should go out again.
  if (doc.planned && byId(query.get('one')) && !body.to.includes(query.get('one'))) body.to.push(query.get('one'));

  // Text that couldn't reach the server waits on this device, so nothing written is lost.
  const shelf = `unsaved:${doc.id || 'new'}`;
  let dirty = false, trouble = null, savedAt = 0, saving = null, saveTimer, checkTimer, checks = {}, checkTurn = 0, ended = false, uploads = [], attempt = {}, mode = 'write', night = false, done = null, dismissed = '';
  let one = byId(query.get('one')) ? query.get('one') : '', see = one || body.to[0] || accounts[0]?.id || '';
  try {
    const kept = JSON.parse(localStorage.getItem(shelf) || 'null');
    if (kept && kept.profile === doc.profile && kept.body) {
      for (const key of Object.keys(body)) if (key in kept.body) body[key] = kept.body[key];
      body.to = body.to.filter(byId);
      if (doc.id && !doc.planned) doc.revision = kept.revision;
      dirty = true;
      toast('We brought back what wasn’t saved yet');
    }
  } catch { localStorage.removeItem(shelf); }

  const evening = () => `${today(zone)}T18:00`, morning = () => `${plusDays(today(zone), 1)}T09:00`;
  if (!body.when.local && body.when.mode === 'pick') {
    const day = query.get('day'), soon = wall(now() + 5400, zone);
    body.when.local = day && /^\d{4}-\d\d-\d\d$/.test(day) ? day === today(zone) ? soon.slice(0, 14) + '00' : `${day}T09:00` : morning();
  }
  let preset = body.when.mode === 'now' ? 'now' : body.when.local === evening() && now() < instant(evening(), zone) ? 'evening' : body.when.local === morning() ? 'morning' : 'pick';
  if (!doc.id && !dirty) body.to = accounts.filter((item) => item.health === 'ok').map((item) => item.id);

  const textOf = (id) => body.own[id]?.text ?? body.text, mediaOf = (id) => body.own[id]?.media ?? body.media;
  const setOwn = (id, key, value) => { const own = { ...body.own[id] }; if (value === undefined) delete own[key]; else own[key] = value; if (Object.keys(own).length) body.own[id] = own; else delete body.own[id]; };
  const zoneFor = (id) => (body.split && body.at[id]?.zone) || body.when.zone || (body.split && byId(id)?.zone) || zone;
  const timeFor = (id) => body.split ? body.at[id] || { local: '', fold: null } : body.when;
  const isNow = () => body.when.mode === 'now' && !body.split;

  // What stops one network. Counting and time are checked here right away; money, repeats and files come from the server.
  function review(id) {
    const account = byId(id), text = textOf(id), media = mediaOf(id), limit = rule(account).limit, used = count(account.network, text), problems = [], when = timeFor(id);
    if (!text.trim() && !media.length) problems.push({ kind: 'empty' });
    if (used > limit) problems.push({ kind: 'long', over: used - limit });
    let due = now();
    if (!isNow()) {
      const found = when.local.length === 16 ? instants(when.local, zoneFor(id)) : null;
      if (!found) problems.push({ kind: 'when' });
      else if (!found.length) problems.push({ kind: 'gap' });
      else if (found.length > 1 && when.fold === null) problems.push({ kind: 'twice' });
      due = found?.length ? found[when.fold ? found.length - 1 : 0] : null;
      if (due !== null && due < now()) problems.push({ kind: 'past' });
    }
    for (const problem of checks[id] || []) if (!['empty', 'long', 'when', 'gap', 'twice', 'past'].includes(problem.kind)) problems.push(problem);
    return { account, id, text, media, used, limit, due, problems, own: body.own[id]?.text !== undefined };
  }
  const chosen = () => body.to.filter((id) => !gone(id)).map(review);

  // Saving
  const status = h('span', { class: 'soft', role: 'status' });
  const notices = h('div', { class: 'stack' });
  const something = () => Boolean(body.text.trim() || body.media.length || Object.keys(body.own).length);
  function said() {
    status.textContent = doc.planned ? '' : saving ? 'Saving' : trouble ? '' : savedAt ? `Saved at ${clock(savedAt, zone)}` : '';
  }
  function keep() { try { localStorage.setItem(shelf, JSON.stringify({ profile: doc.profile, revision: doc.revision, body })); } catch { /* A full or closed storage only loses the spare copy. */ } }
  async function save() {
    clearTimeout(saveTimer);
    if (doc.planned || (!doc.id && !something())) return;
    if (saving) { await saving.catch(() => {}); if (dirty) await save(); return; }
    dirty = false;
    saving = post('draft', { ...(doc.id ? { id: doc.id, revision: doc.revision } : {}), profile: doc.profile, body });
    said();
    try {
      const answer = await saving, fresh = !doc.id;
      Object.assign(doc, { id: answer.id, revision: answer.revision });
      savedAt = answer.at;
      trouble = null;
      if (fresh && !ended) history.replaceState(null, '', `/write?id=${doc.id}`);
      if (!dirty) { localStorage.removeItem(shelf); localStorage.removeItem('unsaved:new'); }
    } catch (error) {
      dirty = true;
      trouble = error;
      if (error.kind === 'clash') localStorage.removeItem(shelf); else keep();
      throw error;
    } finally {
      saving = null;
      if (!ended) { said(); drawNotices(); }
    }
  }
  function change() {
    if (trouble?.kind === 'clash' || trouble?.kind === 'planned') return drawAll();
    dirty = true;
    keep();
    clearTimeout(saveTimer);
    if (!doc.planned) saveTimer = setTimeout(() => save().catch(() => {}), 900);
    clearTimeout(checkTimer);
    checkTimer = setTimeout(check, 500);
    return drawLive();
  }
  async function check() {
    if (!body.to.length || !something()) return;
    const mine = ++checkTurn;
    try {
      const { items } = await post('check', { profile: doc.profile, body, ...(doc.planned ? { post: doc.id } : {}) });
      if (mine === checkTurn && !ended) { checks = Object.fromEntries(items.map((item) => [item.account, item.problems])); drawLive(); }
    } catch { /* The server checks everything once more before it plans anything. */ }
  }

  function drawNotices() {
    const wrong = !doc.planned && trouble && !done && (trouble.kind === 'clash'
      ? h('div', { class: 'banner', role: 'alert' }, h('div', {}, h('strong', {}, 'You changed this somewhere else too. '), 'We kept both versions, so nothing is lost.'), link(`/drafts?id=${doc.id}`, 'Compare them', { class: 'button slim' }))
      : h('div', { class: 'banner coral', role: 'alert' }, h('div', {}, h('strong', {}, 'Not saved yet. '), trouble.status === 0 ? 'Your text is safe on this device. We’ll save it when you’re back online.' : trouble.message), button('Try again', save, { class: 'slim' })));
    const away = app.profile.id !== doc.profile && h('div', { class: 'banner', role: 'status' }, h('div', {}, `You’re now posting as ${app.profile.name}. This post still belongs to ${owner.name}.`), textButton(`Go back to ${owner.name}`, () => { localStorage.setItem('profile', doc.profile); return app.reload().then(drawNotices); }));
    const first = doc.parts.filter((part) => !LEFT.includes(part.state)).map((part) => part.due).sort((a, b) => a - b)[0];
    const editing = doc.planned && !done && h('div', { class: 'banner lav' }, h('div', {}, h('strong', {}, 'You’re editing a planned post. '), first ? `The old version goes out ${whenWords(first, zone)} unless you save this one.` : 'Parts that already went out stay as they are.'),
      dirty && button('Throw away changes', () => ask({ title: 'Throw away your changes?', text: 'The planned version stays as it was.', yes: 'Throw them away', no: 'Keep writing', careful: true }).then((yes) => { if (yes) { dirty = false; localStorage.removeItem(shelf); return openPage(); } return undefined; }), { class: 'slim' }));
    show(notices, away, editing, wrong);
  }

  // Step 1
  const box = h('textarea', { id: 'txt', rows: 10, maxlength: app.me.limits.text, 'aria-describedby': 'tn', oninput: () => { if (one) setOwn(one, 'text', box.value); else body.text = box.value; change(); } });
  const label = h('label', { class: 'field', for: 'txt' }), under = h('div', { id: 'tn' }), files = h('div', {}), places = h('fieldset', {}), lookBox = h('div', {}), whenBox = h('div', {}), sumBox = h('div', {});
  const back = h('div', {});
  const picker = h('input', { type: 'file', accept: 'image/jpeg,image/png,image/webp,video/mp4,.mp4', multiple: true, hidden: true, onchange: () => { add([...picker.files]); picker.value = ''; } });

  function drawText(focus) {
    const account = byId(one);
    show(back, account && textButton('Back to the text for all networks', () => { one = ''; drawText(true); drawFiles(); }));
    label.textContent = account ? `Text for ${name(account)} only` : 'Your text';
    if (box.value !== (account ? textOf(one) : body.text)) box.value = account ? textOf(one) : body.text;
    if (focus) box.focus();
    drawNote();
  }
  function drawNote() {
    const account = byId(one), text = one ? textOf(one) : body.text, wrong = badLink(text), own = body.to.filter((id) => body.own[id]?.text !== undefined);
    const used = account && count(account.network, text), limit = account && rule(account).limit;
    if (account && used > limit) box.setAttribute('aria-invalid', 'true'); else box.removeAttribute('aria-invalid');
    show(under, h('p', { class: account && used > limit ? 'bad' : 'soft', css: { 'margin-top': '7px' } }, account ? used > limit ? `Too long by ${plural(used - limit, 'character')}.` : `${used} of ${limit} characters. The other networks don’t change.` : own.length ? `${list(own.map((id) => name(byId(id))))} ${own.length === 1 ? 'keeps its' : 'keep their'} own text, so this edit doesn’t reach ${own.length === 1 ? 'it' : 'them'}.` : 'Used on every network, unless you change it for one.'),
      account && body.own[one]?.text !== undefined && textButton('Use the same text as the others', () => { setOwn(one, 'text'); drawText(true); change(); }),
      !account && own.length > 0 && textButton('Use this text everywhere', async () => { if (await ask({ title: 'Use one text everywhere?', text: `The own text for ${list(own.map((id) => name(byId(id))))} is replaced.`, yes: 'Use this text' })) { own.forEach((id) => setOwn(id, 'text')); change(); } }),
      wrong && dismissed !== wrong.bad && h('div', { class: 'box sun', role: 'status' }, h('strong', {}, 'Check this link'), h('p', {}, `“${wrong.bad}” doesn’t look right.${wrong.good ? ` Did you mean ${wrong.good}?` : ''}`), h('div', { class: 'row' },
        wrong.good && textButton('Fix the link', () => { box.value = text.replace(wrong.bad, wrong.good); box.dispatchEvent(new Event('input')); box.focus(); }), textButton('Keep it as it is', () => { dismissed = wrong.bad; drawNote(); box.focus(); }))));
  }

  // Pictures and video
  const current = () => one ? mediaOf(one) : body.media;
  const setCurrent = (value) => { if (one && body.own[one]?.media) setOwn(one, 'media', value); else body.media = value; };
  function add(found) {
    for (const file of found) {
      const isVideo = file.type.startsWith('video/') || /\.mp4$/i.test(file.name), isImage = /^image\/(jpeg|png|webp|gif)$/.test(file.type), limits = app.me.limits;
      const entry = { key: newKey(), file, at: 0, one: one && body.own[one]?.media ? one : '', state: 'going' };
      if (current().length + uploads.filter((item) => item.state !== 'wrong').length >= limits.media) { toast(`You can add up to ${limits.media} pictures, or one video.`, { bad: true }); return; }
      if (!isVideo && !isImage) Object.assign(entry, { state: 'wrong', words: `${file.name} isn’t a picture or a video. Use JPG, PNG, WebP or MP4.` });
      else if (file.size > (isImage ? limits.image : limits.upload)) Object.assign(entry, { state: 'wrong', words: `${file.name} is ${size(file.size)}. The limit is ${size(isImage ? limits.image : limits.upload)}.` });
      uploads.push(entry);
      if (entry.state === 'going') upload(entry);
    }
    drawFiles();
    drawLive();
  }
  async function upload(entry) {
    entry.state = 'going';
    entry.stop = new AbortController();
    drawFiles();
    try {
      if (!entry.id) Object.assign(entry, await post('media', { profile: doc.profile, name: entry.file.name.slice(-120), size: entry.file.size }));
      while (entry.at < entry.file.size) {
        if (entry.stop.signal.aborted) return;
        entry.at = (await put(`media/${entry.id}?at=${entry.at}`, entry.file.slice(entry.at, entry.at + entry.piece), entry.stop.signal)).have;
        const bar = files.querySelector(`[data-up="${entry.key}"]`);
        if (bar) { bar.value = entry.at / entry.file.size; bar.nextSibling.textContent = `${Math.floor(entry.at / entry.file.size * 100)}%`; }
      }
      entry.state = 'finishing';
      drawFiles();
      const file = await post(`media/${entry.id}/finish`);
      doc.files[file.id] = file;
      uploads = uploads.filter((item) => item !== entry);
      const item = { id: file.id, alt: '', small: [] };
      if (entry.one && body.own[entry.one]?.media) setOwn(entry.one, 'media', [...body.own[entry.one].media, item]); else body.media = [...body.media, item];
      if (!ended) { drawFiles(); change(); }
    } catch (error) {
      if (error.name === 'AbortError' || entry.stop.signal.aborted) return;
      if (error.data?.have !== undefined) { entry.at = error.data.have; upload(entry); return; }
      Object.assign(entry, error.status === 0 ? { state: 'failed', words: 'It didn’t upload. The connection dropped.' } : { state: 'wrong', words: error.message });
      if (!ended) { drawFiles(); drawLive(); }
    }
  }
  const stop = (entry) => { entry.stop?.abort(); uploads = uploads.filter((item) => item !== entry); if (entry.id && entry.state !== 'wrong') post(`media/${entry.id}/stop`).catch(() => {}); drawFiles(); drawLive(); };
  function drawFiles() {
    const items = current(), shared = Boolean(one) && !body.own[one]?.media, full = items.length + uploads.length >= app.me.limits.media;
    const turn = (index, by) => { const next = [...items]; [next[index], next[index + by]] = [next[index + by], next[index]]; setCurrent(next); drawFiles(); change(); };
    show(files, items.map((item, index) => {
      const file = doc.files[item.id] || {}, video = file.kind === 'video', id = `alt-${item.id}`;
      return h('div', { class: 'file' }, video ? h('video', { class: 'thumb', src: `/media/${item.id}/clean`, preload: 'metadata', muted: true }) : h('img', { class: 'thumb', src: `/media/${item.id}/thumb`, alt: '' }),
        h('div', {}, h('label', { class: 'field', for: id }, video ? 'What happens in the video?' : 'What’s in the picture?', h('span', { class: 'soft' }, item.alt.trim() ? 'Read aloud to people who can’t see it.' : 'People who can’t see it won’t know. Add a few words.'))),
        h('div', { class: 'whole' }, h('textarea', { id, class: 'short', rows: 2, maxlength: app.me.limits.alt, value: item.alt, disabled: shared, 'data-key': id, oninput: (event) => { item.alt = event.target.value; change(); } }),
          !shared && h('div', { class: 'row' }, items.length > 1 && [button('↑', () => turn(index, -1), { class: 'slim', 'data-key': `up-${item.id}`, 'aria-label': `Move file ${index + 1} up`, 'aria-disabled': index === 0 ? true : null }), button('↓', () => turn(index, 1), { class: 'slim', 'data-key': `down-${item.id}`, 'aria-label': `Move file ${index + 1} down`, 'aria-disabled': index === items.length - 1 ? true : null })],
            textButton('Remove', () => { const before = items, where = one; setCurrent(items.filter((other) => other !== item)); drawFiles(); change(); toast(video ? 'Video removed' : 'Picture removed', { undo: () => { if (one === where) { setCurrent(before); drawFiles(); change(); } } }); }, { 'aria-label': `Remove file ${index + 1}` }))));
    }), uploads.map((entry) => h('div', { class: `box ${entry.state === 'wrong' || entry.state === 'failed' ? 'coral' : ''}`, css: { 'margin-top': '10px' }, role: entry.state === 'wrong' ? 'alert' : null },
      entry.state === 'going' ? [h('strong', {}, entry.file.name), h('progress', { 'data-up': entry.key, value: entry.at / entry.file.size, max: 1, 'aria-label': `Uploading ${entry.file.name}` }), h('span', { class: 'soft' }, `${Math.floor(entry.at / entry.file.size * 100)}%`), ' ', textButton('Stop', () => stop(entry))]
        : entry.state === 'finishing' ? h('p', { class: 'row', role: 'status' }, spinner(), 'Preparing it for each network')
          : [h('strong', {}, entry.state === 'wrong' ? 'We can’t use this file' : 'It didn’t upload'), h('p', {}, entry.words), h('div', { class: 'row' }, entry.state === 'failed' && textButton('Try again', () => { upload(entry); }), textButton('Remove', () => stop(entry)))])),
    shared ? h('div', {}, h('p', { class: 'soft small' }, items.length ? 'Same pictures as the other networks.' : 'No pictures, like the other networks.'), textButton('Use other pictures here', () => { setOwn(one, 'media', items.map((item) => ({ ...item }))); drawFiles(); change(); }))
      : [!full && (items.length || uploads.length ? textButton('Add another picture or a video', () => picker.click()) : h('div', { class: 'drop' }, h('p', { class: 'soft' }, 'Drop a picture or a video here, or paste it'), textButton('Choose a file', () => picker.click()))), one && textButton('Use the same pictures as the others', () => { setOwn(one, 'media'); drawFiles(); change(); })]);
  }

  // Where it goes
  function drawPlaces() {
    if (!accounts.length) return show(places, h('legend', { class: 'field' }, 'Where should it go?'), h('div', { class: 'box' }, h('strong', {}, 'Nowhere to post yet'), h('p', {}, 'Link an account first. Your text stays here.'), link('/link', 'Link an account', { class: 'text' })));
    return show(places, h('legend', { class: 'field', css: { padding: '14px 0 6px', 'font-size': '1.125rem' } }, 'Where should it go?'), accounts.map((account) => {
      const { id } = account, on = body.to.includes(id), left = gone(id), item = review(id), long = item.problems.find((problem) => problem.kind === 'long'), other = item.problems.find((problem) => ['big', 'media', 'repeat', 'cap', 'uploading'].includes(problem.kind)), room = item.limit - item.used;
      const words = left ? 'Already out. It stays as it is.' : !on ? 'Won’t go here' : item.problems.some((problem) => problem.kind === 'empty') ? 'Nothing written yet' : long ? `Too long by ${plural(long.over, 'character')}` : other ? other.words : account.health === 'signin' ? 'It waits on hold until you sign in again' : account.health === 'unlinked' ? 'It waits on hold until you link it again' : room < 20 ? `${plural(room, 'character')} left` : item.own ? 'Has its own text' : 'Fits';
      return h('div', { class: 'line' }, h('label', { class: 'fill tick', css: { gap: '14px' } }, h('input', { type: 'checkbox', 'data-key': `to-${id}`, checked: on, disabled: Boolean(left), onchange: (event) => { body.to = accounts.map((row) => row.id).filter((key) => key === id ? event.target.checked : body.to.includes(key)); if (event.target.checked) see = id; drawWhen(); change(); } }),
        h('span', {}, h('strong', { css: { 'font-size': '1.125rem' } }, name(account)), h('span', { class: on && (long || other) && !left ? 'bad small' : 'soft', css: { display: 'block' } }, words), account.network === 'x' && on && !left && something() && h('span', { class: 'soft' }, `X charges ${dollars(price(id))} for this post`))),
      !left && textButton(on && long ? 'Shorten' : 'Change text', () => { one = id; see = id; drawText(true); drawFiles(); drawLook(); }, { 'aria-label': `${on && long ? 'Shorten' : 'Change text'} for ${name(account)}`, 'data-key': `own-${id}` }));
    }));
  }
  const price = (id) => (hasLink(textOf(id)) ? app.me.money.link : app.me.money.plain) + app.me.money.alt * mediaOf(id).filter((item) => item.alt).length;

  // Step 2
  const preview = (id, dark) => { const account = byId(id); return look({ network: account.network, person: account.name, handle: account.handle, text: textOf(id), files: mediaFiles(mediaOf(id), doc.files), limit: rule(account).limit, ...(dark === undefined ? {} : { dark }) }); };
  const verdict = (id) => { const item = review(id), network = name(item.account); return item.problems.some((problem) => problem.kind === 'long') ? h('p', { class: 'bad' }, `The marked part doesn’t fit on ${network}.`) : h('p', { class: 'soft' }, !textOf(id).trim() && !mediaOf(id).length ? 'Your text shows up here.' : item.account.network === 'linkedin' && textOf(id).length > 130 ? 'LinkedIn hides the rest until people press “more”.' : `Looks good on ${network}.`); };
  function drawLook() {
    if (!accounts.length) return show(lookBox, h('p', { class: 'soft' }, 'Link an account to see how your post will look.'));
    if (!byId(see)) see = accounts[0].id;
    return show(lookBox, h('div', { class: 'looks', role: 'group', 'aria-label': 'Choose a network to preview' }, accounts.map((account) => h('button', { type: 'button', 'data-key': `see-${account.id}`, 'aria-pressed': account.id === see, onclick: () => { see = account.id; drawLook(); } }, name(account)))), preview(see), h('div', { role: 'status', css: { 'margin-top': '12px' } }, verdict(see)), accounts.length > 1 && textButton('See all of them together', () => { mode = 'all'; drawAll(); document.getElementById('all').focus(); }));
  }

  // Step 3
  function drawWhen() {
    const setLocal = (value, spot) => { spot.local = value; spot.fold = null; };
    const pair = (spot, words, redraw) => {
      const day = h('input', { type: 'date', value: spot.local.slice(0, 10), min: today(zone), 'data-key': `${words}-day`, 'aria-label': `${words}, day` }), time = h('input', { type: 'time', value: spot.local.slice(11), 'data-key': `${words}-time`, 'aria-label': `${words}, time` });
      let waiting;
      const read = () => {
        clearTimeout(waiting);
        const value = day.value && time.value ? `${day.value}T${time.value.slice(0, 5)}` : day.value ? `${day.value}T` : '';
        // Nothing new means nothing to redraw. A redraw while a button is being pressed would swallow the click.
        if (value === spot.local) return;
        setLocal(value, spot);
        redraw?.();
        change();
      };
      // Safari reports a change only when the field is left, so typing counts too, after a short pause.
      const soon = () => { clearTimeout(waiting); waiting = setTimeout(read, 400); };
      for (const input of [day, time]) { input.addEventListener('change', read); input.addEventListener('input', soon); }
      return h('div', { class: 'pair' }, day, time);
    };
    const going = body.to.filter((id) => !gone(id));
    const choices = [['now', 'Right now', ''], now() < instant(evening(), zone) ? ['evening', 'This evening', '18:00'] : null, ['morning', 'Tomorrow morning', '09:00'], ['pick', 'Pick a day and time', '']].filter(Boolean);
    const choose = (key) => { preset = key; body.when.mode = key === 'now' ? 'now' : 'pick'; if (key === 'evening') setLocal(evening(), body.when); if (key === 'morning') setLocal(morning(), body.when); drawWhen(); change(); if (key === 'pick') whenBox.querySelector('input[type=date]')?.focus(); };
    const zoneField = field({ label: 'Time zone', options: zones().map((item) => [item === zone ? '' : item, `${item === 'UTC' ? 'UTC' : item.replaceAll('_', ' ')}${item === zone ? ' (yours)' : ''}`]), value: body.when.zone && body.when.zone !== zone ? body.when.zone : '', 'data-key': 'zone', onchange: (event) => { body.when.zone = event.target.value; body.when.fold = null; for (const spot of Object.values(body.at)) spot.fold = null; drawWhen(); change(); } });
    const lateField = field({ label: 'If Schedmen is switched off then', options: [['', `${lateOptions.find(([key]) => key === owner.late)[1]} (your usual)`], ...lateOptions.filter(([key]) => key !== owner.late)], value: body.when.late === owner.late ? '' : body.when.late, 'data-key': 'late', onchange: (event) => { body.when.late = event.target.value; change(); } });
    const opened = whenBox.querySelector('details')?.open || Boolean(body.when.zone || body.when.late);
    show(whenBox, segments('One time or several', [['one', 'Same time everywhere'], ['many', 'A time for each network']], body.split ? 'many' : 'one', (key) => {
      body.split = key === 'many';
      if (body.split) { if (body.when.mode === 'now') { body.when.mode = 'pick'; preset = 'pick'; } for (const id of going) body.at[id] ||= { local: body.when.local, zone: '', fold: body.when.fold }; }
      drawWhen(); change();
    }, { class: 'switch tall' }), h('div', { css: { height: '16px' } }),
    body.split ? h('div', { class: 'stack' }, going.length ? going.map((id) => {
      const spot = body.at[id] ||= { local: body.when.local, zone: '', fold: null }, hint = h('span', { class: 'soft' }), tell = () => { const own = zoneFor(id); hint.textContent = spot.local.length === 16 ? `, ${dayWord(spot.local.slice(0, 10), zone)}${own === zone ? '' : `, ${city(own)} time`}` : ''; };
      tell();
      return h('fieldset', {}, h('legend', { class: 'field' }, name(byId(id)), hint), pair(spot, name(byId(id)), tell));
    }) : h('p', { class: 'soft' }, 'Choose at least one network in step 1.'))
      : h('fieldset', { class: 'stack' }, h('legend', { class: 'hide' }, 'When should it go out?'), choices.map(([key, words, more]) => h('label', { class: 'choice' }, h('input', { type: 'radio', name: 'when', 'data-key': `when-${key}`, checked: key === preset, onchange: () => choose(key) }), h('strong', {}, words), h('span', { class: 'soft' }, more))), preset === 'pick' && pair(body.when, 'When')),
    !isNow() && h('details', { open: opened, css: { 'margin-top': '10px' } }, h('summary', {}, 'More options'), h('div', { class: 'stack' }, zoneField.node, lateField.node)));
  }

  const go = mainButton('', () => plan(), { class: 'full', 'data-key': 'go' });
  function reviewAll() {
    const items = chosen(), ok = items.filter((item) => !item.problems.length), bad = items.filter((item) => item.problems.length), kinds = (kind) => items.some((item) => item.problems.some((problem) => problem.kind === kind));
    const pastWords = body.split ? 'One of the times has already passed. Pick a later one.' : 'That time has already passed. Pick a later one.';
    const blocker = !accounts.length ? 'Link an account first.' : !items.length ? (doc.planned && body.to.length ? '' : 'Choose at least one network in step 1.') : kinds('empty') ? 'Write something in step 1 first.' : uploads.some((item) => ['going', 'finishing'].includes(item.state)) ? 'Wait until the upload is done.' : kinds('when') ? 'Pick a day and a time.' : kinds('past') ? pastWords : kinds('gap') || kinds('twice') ? 'Choose another time first.' : !ok.length ? 'Fix what’s marked in red first.' : trouble?.kind === 'clash' ? 'Compare the two versions first.' : '';
    return { items, ok, bad, blocker };
  }
  function whenText(ok) {
    if (isNow()) return ['right now', ''];
    const row = ok.toSorted((a, b) => a.due - b.due), first = row[0], last = row.at(-1);
    if (!first) return ['', ''];
    if (first.due === last.due) return [whenWords(first.due, zoneFor(first.id), zone), ''];
    return ['at their own times', ` First is ${name(first.account)}, ${whenWords(first.due, zoneFor(first.id), zone)}. Last is ${name(last.account)}, ${whenWords(last.due, zoneFor(last.id), zone)}.`];
  }
  const leaveOut = (id) => textButton(`Leave ${name(byId(id))} out`, () => { body.to = body.to.filter((key) => key !== id); drawWhen(); change(); sumBox.querySelector('.text,.button')?.focus(); });
  function fixes(item) {
    const network = name(item.account), problem = item.problems.find((found) => !['empty', 'when', 'past'].includes(found.kind));
    if (!problem) return null;
    const local = timeFor(item.id).local, own = zoneFor(item.id), time = local.slice(11), shift = (hours) => { const next = wall(Date.parse(local + ':00Z') / 1000 + hours * 3600, 'UTC'); return textButton(`Use ${next.slice(11)}`, () => { const spot = body.split ? body.at[item.id] : body.when; spot.local = next; spot.fold = null; preset = 'pick'; drawWhen(); change(); }); };
    const [title, text, ...acts] = {
      long: () => [`The text is too long for ${network}.`, '', textButton(`Shorten it for ${network}`, () => { one = item.id; see = item.id; drawText(true); drawFiles(); drawLook(); }), leaveOut(item.id)],
      big: () => [`A picture is too big for ${network}.`, `We can make a smaller copy for ${NAMES[item.account.network]}. The other networks keep the original.`, textButton('Make a smaller copy', async () => {
        const limit = rule(item.account).image, network_ = item.account.network;
        for (const file of mediaOf(item.id)) if (doc.files[file.id]?.kind === 'image' && doc.files[file.id].sizes.clean > limit) { doc.files[file.id] = await post(`media/${file.id}/small`); file.small = [...new Set([...file.small, network_])]; }
        clearTimeout(checkTimer); change(); await check();
      }), leaveOut(item.id)],
      cap: () => ['No money left for X.', `This post costs ${dollars(price(item.id))}, and ${dollars(problem.left)} is left of your ${dollars(app.me.money.cap)}.`, link('/settings#limit', 'Change my limit', { class: 'text' }), leaveOut(item.id)],
      repeat: () => ['X doesn’t allow the same post twice within a week.', 'Change the text for X, or pick a later day.', textButton('Change text for X', () => { one = item.id; see = item.id; drawText(true); drawFiles(); }), leaveOut(item.id)],
      gap: () => [`There is no ${time} that night.`, `On ${dayName(local.slice(0, 10), { month: 'long', day: 'numeric' })}, clocks in ${city(own)} jump forward over this time.`, shift(-1), shift(1)],
      twice: () => [`There are two ${time}s that night.`, `Clocks in ${city(own)} go back. Choose which one you want.`, textButton('Choose', async () => { const fold = await which(local, own, instants(local, own)); if (fold !== undefined) { (body.split ? body.at[item.id] : body.when).fold = fold; change(); } })],
    }[problem.kind]?.() || [`${problem.words}`, '', leaveOut(item.id)];
    return h('div', { class: 'box coral icon' }, face('failed', 40), h('div', {}, h('strong', {}, title), text && h('p', {}, text), h('div', { class: 'row', css: { gap: '0 18px' } }, acts)));
  }
  function drawSummary() {
    const { ok, bad, blocker } = reviewAll(), [when, span] = whenText(ok), x = ok.find((item) => item.account.network === 'x') || bad.find((item) => item.account.network === 'x'), names = list(ok.map((item) => name(item.account)));
    const seen = new Set(), shown = bad.map((item) => { const kind = item.problems.find((found) => !['empty', 'when', 'past'].includes(found.kind))?.kind; if (!kind || (!body.split && ['gap', 'twice'].includes(kind) && seen.has(kind))) return null; seen.add(kind); return fixes(item); });
    show(sumBox, h('div', { class: 'stack', role: 'status', css: { 'margin-top': '16px' } }, shown), x && something() && h('div', { class: 'box', css: { 'margin-top': '16px' } }, h('strong', {}, `On X this post costs ${dollars(price(x.id))}`), hasLink(textOf(x.id)) ? `, because it has a link. Without the link it’s ${dollars(price(x.id) - app.me.money.link + app.me.money.plain)}.` : `. With a link it would be ${dollars(price(x.id) - app.me.money.plain + app.me.money.link)}.`, ' You pay X, not us.', h('br'), link('/x-prices', 'What X charges', { class: 'text' })),
      h('p', { class: blocker && something() ? 'bad' : '', role: 'status', css: { margin: '16px 0 12px', 'font-size': '1.125rem' } }, blocker || (ok.length ? `Goes to ${names} ${when}.${span}` : 'Only your changes to the plan are saved.')), go);
    const label_ = blocker ? 'Not ready yet' : doc.planned ? 'Save changes' : `${isNow() ? 'Post to' : 'Schedule on'} ${networks(ok.length)}`;
    if (!go.classList.contains('busy')) go.replaceChildren(label_);
    go.classList.toggle('dim', Boolean(blocker));
  }

  async function plan() {
    const { ok, bad, blocker } = reviewAll();
    if (blocker) {
      toast(blocker, { bad: true });
      (!something() ? box : whenBox.querySelector('input[type=date]') || places.querySelector('input'))?.focus();
      return;
    }
    const [when, span] = whenText(ok), names = list(ok.map((item) => name(item.account))), skip = bad.map((item) => item.id), charged = ok.find((item) => item.account.network === 'x');
    const cost = charged ? ` X will charge you ${dollars(price(charged.id))}.` : '', label_ = `${isNow() ? 'Post to' : 'Schedule on'} ${networks(ok.length)}`;
    const send = async () => {
      if (doc.planned) {
        const stamp = JSON.stringify([doc.revision, skip, body]);
        if (attempt.stamp !== stamp) attempt = { stamp, key: newKey() };
        try { return await post('schedule/change', { id: doc.id, revision: doc.revision, key: attempt.key, body, skip }); } catch (error) {
          if (error.kind !== 'left') throw error;
          dirty = false;
          localStorage.removeItem(shelf);
          return { left: error.data.draft, sent: error.data.sent };
        }
      }
      if (dirty || saving || !doc.id) await save();
      const stamp = JSON.stringify([doc.id, doc.revision, skip]);
      if (attempt.stamp !== stamp) attempt = { stamp, key: newKey() };
      return post('schedule', { id: doc.id, revision: doc.revision, key: attempt.key, skip });
    };
    const attemptOnce = async () => { try { return await send(); } catch (error) {
      if (error.kind === 'problems') { checks = {}; for (const problem of error.data.problems) (checks[problem.account] ||= []).push(problem); drawLive(); throw new ApiError('Something changed. Look at what’s marked in red.', 422); }
      if (error.status === 0) throw new ApiError('Nothing is confirmed yet. We couldn’t reach Schedmen. Your post is still here, and trying again can’t plan it twice.', 0);
      throw error;
    } };
    let answer;
    if (skip.length || isNow()) {
      const without = list(bad.map((item) => name(item.account)));
      const agreed = await ask({ title: skip.length ? `${isNow() ? 'Post' : 'Schedule'} without ${without}?` : 'Post it right now?', yes: label_, text: `${rehearsal.on ? 'This is practice, so nothing really goes out. In real use: ' : ''}It goes to ${names} ${isNow() ? 'straight away' : when}.${span}${skip.length && !doc.planned ? ` The ${without} version stays in your drafts so you can fix it later.` : ''}${cost}`, action: async () => { answer = await attemptOnce(); } });
      if (!agreed) return;
    } else answer = await attemptOnce();
    dirty = false;
    localStorage.removeItem(shelf);
    if (answer.left) {
      if (await ask({ title: answer.sent ? 'This one just left' : 'This post changed somewhere else', text: `${answer.sent ? 'The version from before is being sent.' : 'Its plan stays as it is now.'} We kept your changes as a draft.`, yes: 'Open the draft', no: 'See my posts' })) app.go(`/write?id=${answer.left}`); else app.go('/posts');
      return;
    }
    done = { now: isNow(), names, when, span, cost, held: answer.held.map((id) => name(byId(id))), changed: doc.planned };
    clearTimeout(saveTimer); clearTimeout(checkTimer);
    drawAll();
    document.getElementById('done').focus();
    app.reload();
  }

  function finished() {
    const held = done.held.length ? ` ${list(done.held)} ${done.held.length === 1 ? 'waits' : 'wait'} on hold until you sign in again.` : '';
    const text = rehearsal.on && done.names ? `This is practice, so nothing really goes to ${done.names}.${done.now ? '' : ' It will show as practiced when its time comes.'}` : done.now ? `We’re posting to ${done.names}. Today shows you when each one is up.` : done.names ? `Your post goes to ${done.names} ${done.when}.${done.span}${done.cost} You can close this page, we’ll do the rest.` : 'Your changes are saved.';
    return h('section', { id: 'done', tabindex: -1, class: 'card lime done', 'aria-labelledby': 'done-title' }, art('done'), h('h2', { id: 'done-title' }, done.now ? rehearsal.on ? 'Good practice!' : 'On its way!' : done.changed ? 'Changes saved!' : 'All set!'), h('p', {}, text, held), h('div', { class: 'row' }, link(done.now ? '/' : '/posts?tab=coming', 'See my posts', { class: 'button main' }),
      done.now || done.changed ? button('Write another', () => app.go('/write')) : button('Undo', async () => {
        const answer = await post('schedule/undo', { id: doc.id });
        doc.revision = answer.revision;
        done = null;
        savedAt = now();
        said();
        drawAll();
        box.focus();
        toast('Taken back. It’s a draft again.');
        app.reload();
      })));
  }

  let frameId = 0;
  function drawLive() { cancelAnimationFrame(frameId); frameId = requestAnimationFrame(() => { if (ended || done) return; drawNote(); drawPlaces(); if (mode === 'write') drawLook(); drawSummary(); drawNotices(); }); }
  function drawAll() {
    const title = h('div', { class: 'head', css: { 'align-items': 'baseline' } }, h('h1', {}, doc.planned ? 'Edit post' : 'New post'), status);
    if (done) return show(target, title, finished());
    if (mode === 'all') {
      const TINT = { x: 'lav', bluesky: 'sky', threads: 'pink', linkedin: 'lime' };
      const grid = () => h('div', { class: 'grid' }, accounts.map((account) => h('section', { class: `card ${TINT[account.network]}` }, h('div', { class: 'post-head' }, h('h3', {}, name(account)), textButton('Change text', () => { mode = 'write'; one = account.id; see = account.id; drawAll(); box.focus(); }, { 'aria-label': `Change text for ${name(account)}` })), preview(account.id, night), h('div', { css: { 'margin-top': '10px' } }, verdict(account.id)))));
      let shown = grid();
      return show(target, title, h('div', { class: 'head' }, h('h2', { id: 'all', tabindex: -1 }, 'How it looks everywhere'), button('Back to writing', () => { mode = 'write'; drawAll(); }, { class: 'slim' }), h('label', { class: 'tick push' }, h('input', { type: 'checkbox', checked: night, onchange: (event) => { night = event.target.checked; const next = grid(); shown.replaceWith(next); shown = next; } }), 'Show in dark mode')), shown, h('p', { class: 'soft', css: { 'margin-top': '18px' } }, 'This is close to what people will see. Each app may show it a little differently.'));
    }
    drawNotices(); drawText(); drawFiles(); drawPlaces(); drawLook(); drawWhen(); drawSummary();
    return show(target, title, notices, h('div', { class: 'compose' }, h('section', { class: 'card a', 'aria-labelledby': 's1' }, h('h2', { id: 's1' }, '1. Write it'), back, label, box, under, h('div', { css: { 'margin-top': '12px' } }, files), picker, places),
      h('section', { class: 'card lav b', 'aria-labelledby': 's2' }, h('h2', { id: 's2' }, '2. Check it'), lookBox), h('section', { class: 'card c', 'aria-labelledby': 's3' }, h('h2', { id: 's3' }, '3. Choose when'), whenBox, sumBox)));
  }

  const hasFiles = (event) => event.dataTransfer?.types.includes('Files') && !done && mode === 'write' && !(one && !body.own[one]?.media);
  let over = 0;
  const events = [[target, 'dragenter', (event) => { if (hasFiles(event)) { over++; target.classList.add('dragging'); } }], [target, 'dragleave', () => { if (--over <= 0) { over = 0; target.classList.remove('dragging'); } }], [target, 'dragover', (event) => { if (hasFiles(event)) event.preventDefault(); }],
    [target, 'drop', (event) => { over = 0; target.classList.remove('dragging'); if (hasFiles(event)) { event.preventDefault(); add([...event.dataTransfer.files]); } }], [document, 'paste', (event) => { const found = [...(event.clipboardData?.files || [])]; if (found.length && hasFiles({ dataTransfer: { types: ['Files'] } })) { event.preventDefault(); add(found); } }],
    [window, 'online', () => { if (dirty && !doc.planned) save().catch(() => {}); }], [window, 'beforeunload', (event) => { if (uploads.some((item) => item.state === 'going') || (dirty && (doc.planned || trouble))) event.preventDefault(); }]];
  events.forEach(([where, kind, action]) => where.addEventListener(kind, action));
  drawAll();
  if (dirty) change(); else check();
  if (!doc.id || one) box.focus({ preventScroll: true });
  return {
    leave: () => { ended = true; clearTimeout(checkTimer); clearTimeout(saveTimer); cancelAnimationFrame(frameId); events.forEach(([where, kind, action]) => where.removeEventListener(kind, action)); uploads.forEach((item) => item.stop?.abort()); if (dirty && !doc.planned && !trouble) save().catch(() => {}); },
    profile: () => { if (!something() && !doc.id) return openPage(); drawNotices(); return undefined; },
    refresh: () => { if (!done) drawSummary(); }, tick: () => { if (!done && mode === 'write') drawSummary(); },
  };
}
