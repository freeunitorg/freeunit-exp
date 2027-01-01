// SPDX-License-Identifier: Apache-2.0
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { here } from './helpers.mjs';

const cli = here('../bin/nginx2freeunit.mjs');
const fx = (p) => here(`./fixtures/${p}`);
const run = (...args) => spawnSync(process.execPath, [cli, ...args], { encoding: 'utf8' });

test('exit 0 when everything converts; JSON on stdout', () => {
  const r = run('--nginx', fx('own/clean.conf'), '--fpm', fx('own/clean-pool.conf'));
  assert.equal(r.status, 0, r.stderr);
  assert.equal(JSON.parse(r.stdout).applications.drupal.processes, 4);
  assert.match(r.stderr, /Not converted: nothing\./);
});

test('exit 2 when something is not converted; list with file:line on stderr', () => {
  const r = run('--nginx', fx('bench/nginx.conf'), '--fpm', fx('bench/php-fpm.conf'), '--app', 'drupal');
  assert.equal(r.status, 2);
  assert.deepEqual(JSON.parse(r.stdout).listeners, { '*:80': { pass: 'routes' } });
  assert.match(r.stderr, /Not converted \(\d+\)/);
  assert.match(r.stderr, /nginx\.conf:7: index index\.php;/);
  assert.match(r.stderr, /php-fpm\.conf:14: security\.limit_extensions = \.php/);
  assert.match(r.stderr, /Notes \(\d+\)/);
});

test('--quiet hides the notes; --out and --report write files', () => {
  const dir = mkdtempSync(join(tmpdir(), 'n2f-'));
  const r = run('--nginx', fx('bench/nginx.conf'), '--quiet', '--out', join(dir, 'c.json'), '--report', join(dir, 'r.json'));
  assert.equal(r.status, 2);
  assert.equal(r.stdout, '');
  assert.doesNotMatch(r.stderr, /Notes/);
  assert.ok(JSON.parse(readFileSync(join(dir, 'c.json'), 'utf8')).routes);
  assert.ok(JSON.parse(readFileSync(join(dir, 'r.json'), 'utf8')).notConverted.length > 0);
});

test('--root replaces the document root', () => {
  const r = run('--nginx', fx('own/clean.conf'), '--root', '/var/www/x');
  assert.equal(JSON.parse(r.stdout).routes[1].action.share, '/var/www/x$uri');
});

test('exit 1 on usage, file and parse errors', () => {
  assert.equal(run().status, 1);
  assert.equal(run('--nginx').status, 1);
  assert.equal(run('--bogus', 'x').status, 1);
  assert.equal(run('--nginx', fx('nope.conf')).status, 1);
  const bad = run('--nginx', fx('own/rules-pool.conf'));
  assert.equal(bad.status, 1);
  assert.equal(bad.stdout, '');
  assert.match(bad.stderr, /error: rules-pool\.conf/);
});

test('--profile drupal adds the recipe steps; an unknown profile exits 1', () => {
  const r = run('--nginx', fx('bench/nginx.conf'), '--fpm', fx('bench/php-fpm.conf'), '--profile', 'drupal');
  assert.equal(r.status, 2);
  const routes = JSON.parse(r.stdout).routes;
  assert.equal(routes[0].match.uri[0], '!*/.well-known/*');
  assert.ok(routes[1].match.uri.includes('/core/authorize.php'));
  assert.match(r.stderr, /Profile drupal: the PHP route uses the PHP entry points/);
  const eq = run('--nginx', fx('bench/nginx.conf'), '--profile=drupal', '--quiet');
  assert.equal(eq.stdout, run('--nginx', fx('bench/nginx.conf'), '--profile', 'drupal', '--quiet').stdout);
  const bad = run('--nginx', fx('bench/nginx.conf'), '--profile', 'wordpress');
  assert.equal(bad.status, 1);
  assert.equal(bad.stdout, '');
  assert.match(bad.stderr, /--profile needs one of: drupal/);
});

test('the default application name is drupal', () => {
  const r = run('--nginx', fx('own/clean.conf'));
  assert.deepEqual(Object.keys(JSON.parse(r.stdout).applications), ['drupal']);
  assert.match(run('--help').stdout, /--app NAME +application name \(default: drupal\)/);
});

test('--help and --version exit 0', () => {
  assert.equal(run('--help').status, 0);
  assert.match(run('--version').stdout, /^\d+\.\d+\.\d+\n$/);
});
