// SPDX-License-Identifier: Apache-2.0
//
// web/lib/ must hold the same core as src/, and samples.js must match the
// fixtures.  Fix a failure with: node scripts/sync-web.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { here } from './helpers.mjs';
import { coreFiles, samplesModule } from '../scripts/sync-web.mjs';

test('web/lib has the same core files as src', () => {
  const lib = readdirSync(here('../web/lib')).filter((f) => f !== 'samples.js').sort();
  assert.deepEqual(lib, coreFiles());
  for (const f of coreFiles()) {
    assert.equal(readFileSync(here(`../web/lib/${f}`), 'utf8'), readFileSync(here(`../src/${f}`), 'utf8'), `web/lib/${f} is out of date`);
  }
});

test('web/lib/samples.js matches the fixtures', () => {
  assert.equal(readFileSync(here('../web/lib/samples.js'), 'utf8'), samplesModule());
});

test('web/index.html imports only relative modules at or below its folder', () => {
  const html = readFileSync(here('../web/index.html'), 'utf8');
  const imports = [...html.matchAll(/from\s+['"]([^'"]+)['"]/g)].map((m) => m[1]);
  assert.ok(imports.length > 0);
  for (const p of imports) assert.match(p, /^\.\/[^.]/, p);
  assert.doesNotMatch(html, /<script[^>]+src=["']https?:/);
  assert.doesNotMatch(html, /<link[^>]+href=["']https?:/);
  assert.doesNotMatch(html, /fetch\(/);
});

test('web/index.html: default app name drupal, profile select, search meta tag', () => {
  const html = readFileSync(here('../web/index.html'), 'utf8');
  assert.match(html, /<input id="appName" type="text" value="drupal"/);
  assert.match(html, /\|\| 'drupal'/);
  assert.doesNotMatch(html, /\|\| 'app'/);
  assert.match(html, /<select id="profile">\s*<option value="" selected>None<\/option>\s*<option value="drupal">/);
  assert.match(html, /<meta name="claude:search" content="[^"]+">/);
});

test('samples: bench and DDEV use profile drupal, the rules sample none', () => {
  const html = samplesModule();
  const samples = JSON.parse(html.slice(html.indexOf('['), html.lastIndexOf(']') + 1));
  const by = Object.fromEntries(samples.map((s) => [s.id, s.options]));
  assert.equal(by.bench.profile, 'drupal');
  assert.equal(by.ddev.profile, 'drupal');
  assert.equal(by.rules.profile, undefined);
});

test('the core files use no Node-only modules', () => {
  for (const f of coreFiles()) {
    const src = readFileSync(here(`../src/${f}`), 'utf8');
    assert.doesNotMatch(src, /from\s+['"]node:|require\(|\bprocess\.(env|argv|exit|stdout|stderr|cwd)|\b(document|window)\./, f);
  }
});
