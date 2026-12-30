// Checks that the page counts text exactly like the server does.
import { readFileSync } from 'node:fs';
import { count, hasLink } from '../schedmen/static/rules.js';

let wrong = 0;
for (const { text, count: wanted, link } of JSON.parse(readFileSync(new URL('vectors.json', import.meta.url), 'utf8'))) {
  for (const [network, number] of Object.entries(wanted)) {
    const got = count(network, text);
    if (got !== number) { wrong++; console.log(`${network}: ${JSON.stringify(text)} is ${got}, not ${number}`); }
  }
  if (hasLink(text) !== link) { wrong++; console.log(`link: ${JSON.stringify(text)}`); }
}
process.exit(wrong ? 1 : 0);
