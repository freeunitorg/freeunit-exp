// SPDX-License-Identifier: Apache-2.0
//
// One golden test per input file pair.  To rewrite the expected files
// after an intended change: UPDATE_GOLDEN=1 node --test test/*.test.mjs
//
// The own-* pairs use the default application name.  It changed from
// "app" to "drupal", so their golden files changed only in that name.
// The *-drupal pairs use the "drupal" profile.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { convertPair, fixture, here, applyPatch } from './helpers.mjs';
import { BENCH_DIFFERENCES } from './golden/bench-differences.mjs';

const PAIRS = [
  { name: 'ddev', nginx: 'ddev/nginx-site-drupal11.conf', fpm: 'ddev/www.conf', options: { appName: 'drupal' } },
  { name: 'bench-drupal', nginx: 'bench/nginx.conf', fpm: 'bench/php-fpm.conf', options: { profile: 'drupal' } },
  { name: 'ddev-drupal', nginx: 'ddev/nginx-site-drupal11.conf', fpm: 'ddev/www.conf', options: { profile: 'drupal' } },
  { name: 'own-rules', nginx: 'own/rules.conf', fpm: 'own/rules-pool.conf' },
  { name: 'own-clean', nginx: 'own/clean.conf', fpm: 'own/clean-pool.conf' },
  { name: 'own-edge', nginx: 'own/edge.conf', fpm: 'own/edge-pool.conf' },
  { name: 'own-not-converted', nginx: 'own/not-converted.conf', fpm: 'own/not-converted-pool.conf' },
];

// What a golden file holds: the config and where each not-converted item is.
function summary(res) {
  return {
    config: res.config,
    notConverted: res.notConverted.map((n) => `${n.source}:${n.line}: ${n.directive}`),
  };
}

test('bench pair: equal to bench freeunit.json plus the documented differences', () => {
  const res = convertPair('bench/nginx.conf', 'bench/php-fpm.conf', { appName: 'drupal' });
  assert.deepEqual(res.errors, []);
  const bench = JSON.parse(fixture('bench/freeunit.json'));
  for (const d of BENCH_DIFFERENCES) assert.ok(d.reason.length > 20, `difference ${d.path} needs a reason`);
  assert.deepEqual(res.config, applyPatch(bench, BENCH_DIFFERENCES));
});

for (const p of PAIRS) {
  test(`golden: ${p.name}`, () => {
    const res = convertPair(p.nginx, p.fpm, p.options);
    assert.deepEqual(res.errors, []);
    const file = here(`./golden/${p.name}.json`);
    const actual = summary(res);
    if (process.env.UPDATE_GOLDEN || !existsSync(file)) {
      writeFileSync(file, `${JSON.stringify(actual, null, 2)}\n`);
    }
    assert.deepEqual(actual, JSON.parse(readFileSync(file, 'utf8')));
  });
}
