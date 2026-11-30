// Contrôles sur le site construit (dist/) : à lancer après `npm run build`.
import assert from 'node:assert/strict';
import { existsSync, globSync, readFileSync } from 'node:fs';
import test from 'node:test';

const json = (name) => JSON.parse(readFileSync(new URL(`../src/content/${name}.json`, import.meta.url), 'utf8'));
const files = globSync('dist/**/*.html').map((f) => f.replaceAll('\\', '/'));
const html = new Map(files.map((f) => [f, readFileSync(f, 'utf8')]));
const pages = [...html].filter(([f]) => !f.endsWith('404.html'));

test('le site est construit', () => assert.ok(pages.length > 50));

test('chaque preuve citée existe dans le dépôt', () => {
  for (const module of json('modules')) {
    for (const path of module.evidence) {
      assert.ok(existsSync(new URL(`../../${path}`, import.meta.url)), `${module.id} : preuve absente ${path}`);
    }
  }
});

test('aucun matériel n’est déclaré vérifié (aucune qualification réalisée)', () => {
  assert.ok(json('equipment').every((e) => e.level !== 'verified'));
});

test('SEO : titre, description, canonical et hreflang réciproques, un seul h1', () => {
  const seen = new Set();
  for (const [file, body] of pages) {
    assert.match(body, /<meta name="description" content="[^"]{10,}/, file);
    assert.equal(body.match(/<h1[ >]/g)?.length, 1, file);
    const canonical = body.match(/rel="canonical" href="([^"]+)"/)?.[1];
    assert.ok(canonical && !seen.has(canonical), `canonical absent ou dupliqué : ${file}`);
    seen.add(canonical);
  }
  for (const [file, body] of pages) {
    const alternates = [...body.matchAll(/hreflang="(?:fr|en)" href="(https[^"]+)"/g)].map((m) => m[1]);
    assert.equal(alternates.length, 2, file);
    for (const url of alternates) assert.ok(seen.has(url), `${file} -> ${url}`);
  }
});

test('aucun lien interne cassé', () => {
  for (const [file, body] of html) {
    for (const [, path] of body.matchAll(/(?:href|src)="(\/[^"#?]*)"/g)) {
      assert.ok(existsSync(`dist${path}${path.endsWith('/') ? 'index.html' : ''}`), `${file} -> ${path}`);
    }
  }
});

test('compatibilité CSP : ni script exécutable, ni style intégré, ni ressource tierce', () => {
  for (const [file, body] of html) {
    const withoutData = body.replace(/<script type="application\/ld\+json">.*?<\/script>/gs, '');
    assert.doesNotMatch(withoutData, /<script|<style|\sstyle="|\son[a-z]+="/i, file);
    assert.doesNotMatch(body, /(?:src|<link rel="stylesheet" href)="https?:/, file);
  }
});

test('non indexable par défaut', () => {
  if (process.env.PUBLIC_SITE_INDEXABLE === 'true') return;
  for (const [file, body] of html) assert.match(body, /content="noindex, nofollow"/, file);
  assert.match(readFileSync('dist/robots.txt', 'utf8'), /Disallow: \//);
});

test('le formulaire suit son interrupteur', () => {
  const body = html.get('dist/contact/index.html');
  assert.equal(body.includes('action="/api/leads"'), process.env.PUBLIC_LEADS_ENABLED === 'true');
});
