// Barrière de publication : refuse tant que les décisions humaines manquent. Ne publie rien.
import { readFileSync } from 'node:fs';

const site = JSON.parse(readFileSync(new URL('../src/content/site.json', import.meta.url), 'utf8'));
const missing = ['email', 'address', 'registration'].filter((key) => !site[key]);
if (site.legalApproved !== true) missing.push('legalApproved');

if (missing.length) {
  console.error(`Publication refusée. À compléter dans src/content/site.json : ${missing.join(', ')}`);
  process.exit(1);
}
console.log('Prérequis de publication présents.');
