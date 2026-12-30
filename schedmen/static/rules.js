// Counting rules for the page. They mirror rules.py, and tests/vectors.json keeps both equal.
// The server always has the last word before a post is planned.
const ENDINGS = 'com|net|org|io|dev|app|gg|co|me|ai|social|info|xyz|tv|uk|de|fr|eu|us|ca|es|it|nl|pl|ru|jp|br|mx|edu|gov';
// eslint-disable-next-line no-control-regex -- control characters end an address
export const LINK = /https?:\/\/[^\s<>"\x00-\x1f]+/gi;
const BARE = new RegExp(`(?<![\\p{L}\\p{N}_@./:-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\\.)+(?:${ENDINGS})(?![\\p{L}\\p{N}_-]|\\.[\\p{L}\\p{N}_])(?:/[^\\s<>"]*)?`, 'giu');
const EMOJI = /\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3/u;
const PLAIN_X = [[0, 4351], [8192, 8205], [8208, 8223], [8242, 8247]];
const letters = new Intl.Segmenter('en', { granularity: 'grapheme' });
const bytes = new TextEncoder();

export function trim(url) {
  const extra = () => url.split(')').length > url.split('(').length;
  while (url && (".,!?;:'’”»…".includes(url.at(-1)) || (url.endsWith(')') && extra()))) url = url.slice(0, -1);
  return url;
}

export const hasLink = (text) => text.search(LINK) >= 0 || text.search(BARE) >= 0;

const short = (url) => 'a'.repeat(23) + url.slice(trim(url).length);
export const split = (text) => [...letters.segment(text)].map((part) => part.segment);

const weight = {
  x: (part) => EMOJI.test(part) ? 2 : [...part].reduce((sum, char) => {
    const code = char.codePointAt(0);
    return sum + (PLAIN_X.some(([low, high]) => low <= code && code <= high) ? 1 : 2);
  }, 0),
  bluesky: () => 1,
  threads: (part) => EMOJI.test(part) ? bytes.encode(part).length : [...part].length,
  linkedin: (part) => part.length,
};

export function count(network, text) {
  if (network === 'x') text = text.normalize('NFC').replace(LINK, short).replace(BARE, short);
  if (network === 'linkedin') return text.length;
  return split(text).reduce((sum, part) => sum + weight[network](part), 0);
}

// Cut text into the part that fits and the part that doesn't.
export function cut(network, text, limit) {
  if (count(network, text) <= limit) return [text, ''];
  const parts = split(text);
  let low = 0, high = parts.length;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (count(network, parts.slice(0, middle).join('')) <= limit) low = middle; else high = middle - 1;
  }
  return [parts.slice(0, low).join(''), parts.slice(low).join('')];
}

// Find an address that can't be right, with a suggestion when the fix is obvious.
export function badLink(text) {
  const typo = text.match(/\b(htps|htp|http|https|hhttps?|ttps?|htttps?):?\/{1,3}[^\s]+/gi) || [];
  for (const found of typo) {
    const url = trim(found);
    const rest = url.replace(/^[a-z]+:?\/+/i, '');
    const good = /^https?:\/\/[^/]/i.test(url);
    if (!good) return { bad: url, good: 'https://' + rest };
    try {
      const host = new URL(url).hostname;
      if (!host.includes('.') || host.endsWith('.') || host.includes('..')) return { bad: url };
    } catch { return { bad: url }; }
  }
  return null;
}
