// How each state of a post is said and shown. A list always says it in words as well as with a face.
import { clock, span, whenWords, now } from './time.js';

// In practice mode nothing leaves, so no screen may say that something was posted.
export const rehearsal = { on: false };
export const NAMES = { x: 'X', bluesky: 'Bluesky', threads: 'Threads', linkedin: 'LinkedIn' };
export const HOME = { x: 'https://x.com', bluesky: 'https://bsky.app', threads: 'https://www.threads.com', linkedin: 'https://www.linkedin.com' };
export const LATE = { window: 'Post it if less than 30 minutes late', asap: 'Post it as soon as it’s back on', skip: 'Don’t post it, just tell me', ask: 'Ask me for a new time' };
export const lateOptions = Object.entries(LATE);
export const list = (items) => new Intl.ListFormat('en', { style: 'long', type: 'conjunction' }).format(items);
export const plural = (count, one, many = one + 's') => `${count} ${count === 1 ? one : many}`;
export const networks = (count) => plural(count, 'network');
export const dollars = (micros) => {
  const value = micros / 1e6;
  return '$' + (Number.isInteger(value) ? value : value.toFixed(Math.round(micros) % 10000 ? 3 : 2));
};
export const size = (bytes) => bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`;

const WORD = { scheduled: 'Scheduled', preparing: 'Getting ready', publishing: 'Sending', retry: 'Trying again', published: 'Posted', unconfirmed: 'Please check',
  blocked: 'On hold', failed: 'Not posted', paused: 'Paused', cancelled: 'Cancelled', expired: 'Missed', late: 'Running late', draft: 'Draft' };
const refusal = (item) => item.reason.slice('content:'.length).trim();

export function state(item, at = now()) {
  const network = NAMES[item.network], late = item.state === 'scheduled' && item.due < at - 5;
  const kind = late ? 'late' : item.state;
  let word = WORD[kind], note = '';
  if (rehearsal.on && kind === 'published') return { kind, word: 'Practiced', note: `Nothing went to ${network}` };
  if (kind === 'scheduled') note = `In ${span(item.due - at)}`;
  else if (kind === 'late') note = `Planned for ${clock(item.due, item.zone)}. It’s next in line`;
  else if (kind === 'preparing') note = `Goes out at ${clock(item.due, item.zone)}`;
  else if (kind === 'publishing') note = 'This usually takes a few seconds';
  else if (kind === 'retry') note = item.wake > at + 5 ? `Next try in ${span(item.wake - at)}` : 'Next try is coming up';
  else if (kind === 'published') { if (item.sent && item.sent - item.due > 60) word = `Posted, ${span(item.sent - item.due)} late`; if (item.reason === 'you') note = 'You told us it’s there'; }
  else if (kind === 'unconfirmed') note = item.reason === 'restored' ? 'It may have gone out before the backup came back' : 'We don’t know if it went out';
  else if (kind === 'blocked') note = { signin: `Sign in to ${network} again`, unlinked: `Link ${item.handle} again`, cap: 'Over your limit for X', credit: 'No credit left on X' }[item.reason] || '';
  else if (kind === 'failed') note = item.reason.startsWith('content:') ? `${network} didn’t accept it` : item.reason === 'broken' ? 'Something broke here' : `${network} couldn’t be reached`;
  else if (kind === 'expired') note = item.reason === 'ask' ? 'It needs a new time' : 'It was too late to send';
  return { kind, word, note };
}

// The longer story for the panel beside the list.
export function story(item, usual) {
  const network = NAMES[item.network], when = whenWords(item.due, item.zone, usual), at = now(), { kind, note } = state(item, at);
  return {
    scheduled: `Goes to ${network} ${when}. In ${span(item.due - at)}.`,
    late: `Planned for ${when}, ${span(at - item.due)} ago. It’s next in line.`,
    preparing: `We’re getting it ready for ${network}. It still goes out at ${clock(item.due, item.zone)}.`,
    publishing: `On its way to ${network}. This usually takes a few seconds.`,
    retry: `${item.reason === 'slow' ? `${network} asked us to slow down` : item.reason === 'stopped' ? 'Schedmen restarted' : `${network} couldn’t be reached`}, and nothing was posted. ${note}.`,
    published: rehearsal.on ? `This was only practice, so nothing went to ${network}. In real use it would have gone out at ${clock(item.sent || item.due, item.zone)}.` : `On ${network} since ${clock(item.sent || item.confirmed || item.due, item.zone)}. Planned for ${when}.`,
    unconfirmed: `${item.sent ? `We sent it at ${clock(item.sent, item.zone)}` : `It was planned for ${when}`}, but ${item.reason === 'restored' ? 'this backup is older than that' : `${network} didn’t answer`}. It may already be online.`,
    blocked: { signin: `${network} wants you to sign in again. Nothing goes out until then.`, unlinked: `${item.handle} isn’t linked any more. Link it again to send this.`,
      cap: 'You’ve reached your limit for X this month.', credit: 'X says there’s no credit left. Add some in X’s console.' }[item.reason] || 'It waits for you.',
    failed: item.reason.startsWith('content:') ? `${network} didn’t accept it: ${refusal(item).replace(/[.\s]*$/, '')}. Nothing was posted.`
      : item.reason === 'broken' ? 'Something broke in Schedmen before anything was sent.' : `${network} couldn’t be reached in time, so we stopped. Nothing was posted.`,
    paused: `It won’t go to ${network} ${when} unless you start it again.`,
    cancelled: `It won’t go to ${network}. You can still make a copy.`,
    expired: `It was planned for ${when} and couldn’t be sent in time${item.reason === 'skip' ? ', so it stayed here as you asked' : ''}.`,
  }[kind];
}

const EVENT = { scheduled: 'You planned it', changed: 'You changed it', preparing: 'We got it ready', paused: 'You paused it', 'cancel too late': 'You cancelled, but it was already leaving',
  'owner asked to send again': 'You asked to post it again', failed: 'It wasn’t posted', expired: 'It was too late to send' };
export function step(event, item) {
  const network = NAMES[item.network];
  if (rehearsal.on && ['publishing', 'published'].includes(event.kind)) return event.kind === 'publishing' ? 'We pretended to send it' : `Practice is over. Nothing went to ${network}`;
  if (event.kind === 'publishing') return `We sent it to ${network}`;
  if (event.kind === 'published') return event.detail === 'you' ? 'You told us it’s there' : event.detail === 'found' ? `We found it on ${network}` : `${network} confirmed it`;
  if (event.kind === 'confirmed late') return `${network} confirmed it after all`;
  if (event.kind === 'unconfirmed') return event.detail === 'restored' ? 'A backup was restored, so we can’t be sure' : event.detail === 'stopped' ? 'Schedmen stopped while sending' : `No answer from ${network}`;
  if (event.kind === 'looked') return event.detail === 'not there' ? `We looked, and it isn’t on ${network}` : 'We looked, but couldn’t tell yet';
  if (event.kind === 'retry') return { slow: `${network} asked us to slow down`, stopped: 'Schedmen restarted', waiting: 'It waits for another post to this account' }[event.detail] || `${network} couldn’t be reached`;
  if (event.kind === 'blocked') return { signin: `${network} wants you to sign in again`, unlinked: 'The account was unlinked', cap: 'Your limit for X was reached', credit: 'X has no credit left' }[event.detail] || 'On hold';
  if (event.kind === 'cancelled') return 'You called it off';
  return EVENT[event.kind] || event.kind;
}
