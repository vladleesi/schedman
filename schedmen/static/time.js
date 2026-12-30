// Wall-clock times in named zones. Local times are "YYYY-MM-DDTHH:MM", instants are seconds in UTC.
const formats = new Map();
const format = (zone, options) => {
  const key = zone + JSON.stringify(options);
  if (!formats.has(key)) formats.set(key, new Intl.DateTimeFormat('en-US', { timeZone: zone, ...options }));
  return formats.get(key);
};

export const deviceZone = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
export const now = () => Date.now() / 1000;

export function wall(at, zone) {
  const part = {};
  for (const { type, value } of format(zone, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
    .formatToParts(at * 1000)) part[type] = value;
  return `${part.year.padStart(4, '0')}-${part.month}-${part.day}T${part.hour}:${part.minute}`;
}

// All instants a wall-clock time stands for: usually one, two when clocks go back, none when they jump over it.
export function instants(local, zone) {
  const guess = Date.parse(local + ':00Z') / 1000;
  if (Number.isNaN(guess)) return [];
  const found = new Set();
  for (const day of [-86400, 0, 86400]) {
    const shift = Date.parse(wall(guess + day, zone) + ':00Z') / 1000 - (guess + day - (guess + day) % 60);
    if (wall(guess - shift, zone) === local) found.add(guess - shift);
  }
  return [...found].sort((a, b) => a - b);
}

export const instant = (local, zone, fold) => { const found = instants(local, zone); return found[fold ? found.length - 1 : 0]; };
export const plusDays = (day, count) => new Date(Date.parse(day + 'T12:00:00Z') + count * 86400000).toISOString().slice(0, 10);
export const today = (zone) => wall(now(), zone).slice(0, 10);
export const weekday = (day) => (new Date(day + 'T12:00:00Z').getUTCDay() + 6) % 7;

// The first moment of a day. Some zones skip midnight, so look for the first time that exists.
export function dayStart(day, zone) {
  for (const time of ['00:00', '00:30', '01:00', '02:00']) { const found = instants(`${day}T${time}`, zone); if (found.length) return found[0]; }
  return Date.parse(day + 'T00:00:00Z') / 1000;
}

export const dayName = (day, options = { weekday: 'long', month: 'long', day: 'numeric' }) =>
  new Intl.DateTimeFormat('en-US', { ...options, timeZone: 'UTC' }).format(Date.parse(day + 'T12:00:00Z'));
export const clock = (at, zone, seconds = false) => seconds
  ? format(zone, { hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' }).format(at * 1000) : wall(at, zone).slice(11);
export const city = (zone) => (zone.split('/').pop() || zone).replaceAll('_', ' ');

export function dayWord(day, zone) {
  const base = today(zone);
  if (day === base) return 'today';
  if (day === plusDays(base, 1)) return 'tomorrow';
  if (day === plusDays(base, -1)) return 'yesterday';
  return 'on ' + dayName(day, { weekday: 'long', month: 'long', day: 'numeric', ...(day.slice(0, 4) === base.slice(0, 4) || Math.abs(Date.parse(day) - Date.parse(base)) < 150 * 86400000 ? {} : { year: 'numeric' }) });
}

// "tomorrow at 09:00", with the city when it isn't the reader's usual zone.
export const whenWords = (at, zone, usual = zone) => `${dayWord(wall(at, zone).slice(0, 10), zone)} at ${clock(at, zone)}${zone === usual ? '' : `, ${city(zone)} time`}`;

export function span(seconds) {
  const minutes = Math.round(Math.abs(seconds) / 60);
  if (minutes < 1) return 'less than a minute';
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  return `${Math.round(hours / 24)} days`;
}

let known;
export const zones = () => known ||= [...new Set(['UTC', deviceZone, ...(Intl.supportedValuesOf?.('timeZone') || [])])].sort();
