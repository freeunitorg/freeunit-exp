// SPDX-License-Identifier: Apache-2.0
//
// The "drupal" profile: the PHP entry points and the deny list of the
// FreeUnit Drupal how-to (howto/drupal.rst).  Each change it makes must be
// a note.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { convertPair, fixture, lineOf } from './helpers.mjs';
import { DRUPAL_PROFILE, convert } from '../src/index.js';

const P = { profile: 'drupal' };
const bench = convertPair('bench/nginx.conf', 'bench/php-fpm.conf', P);
const ddev = convertPair('ddev/nginx-site-drupal11.conf', 'ddev/www.conf', P);
const own = convertPair('own/profile.conf', null, P);
const rules = convertPair('own/rules.conf', 'own/rules-pool.conf', P);

// The PHP entry points of howto/drupal.rst (docs at 46614be), in its order.
const HOWTO_ENTRY_POINTS = [
  '/core/authorize.php',
  '/core/core.api.php',
  '/core/globals.api.php',
  '/core/install.php',
  '/core/modules/statistics/statistics.php',
  '~^/core/modules/system/tests/https?\\.php',
  '/core/rebuild.php',
  '/index.php',
  '/index.php/*',
  '/update.php',
  '/update.php/*',
];

const has = (res, text) => res.notes.some((n) => n.text.includes(text));
const stepWith = (res, uri) => res.config.routes.findIndex((s) => s.match && [].concat(s.match.uri).includes(uri));

test('profile: the allow-list is the list of the how-to, with /core/authorize.php', () => {
  assert.deepEqual([...DRUPAL_PROFILE.entryPoints], HOWTO_ENTRY_POINTS);
  for (const res of [bench, ddev, own]) {
    const i = stepWith(res, '/core/authorize.php');
    assert.ok(i > 0);
    assert.deepEqual(res.config.routes[i].match.uri, HOWTO_ENTRY_POINTS);
    assert.deepEqual(res.config.routes[i].action, { pass: 'applications/drupal/direct' });
  }
});

test('profile: the allow-list replaces the nginx PHP location regex', () => {
  const uris = bench.config.routes.flatMap((s) => (s.match ? [].concat(s.match.uri) : []));
  assert.ok(!uris.includes('~\\.php$|^/update.php'));
  const line = lineOf(fixture('bench/nginx.conf'), "location ~ '\\.php$|^/update.php'");
  const n = bench.notes.find((x) => x.line === line && x.source === 'nginx.conf');
  assert.match(n.text, /profile drupal replaces this PHP location/);
});

test('profile: every other .php answers 404, right after the entry points', () => {
  for (const res of [bench, ddev, own]) {
    const i = stepWith(res, '/index.php');
    assert.deepEqual(res.config.routes[i + 1], { match: { uri: ['!/index.php', '!/index.php/*', '*.php'] }, action: { return: 404 } });
  }
  assert.ok(has(bench, '"*.php" does not match ".PHP"'));
});

test('profile: the recipe deny list is the first step', () => {
  for (const res of [bench, ddev, own]) {
    assert.deepEqual(res.config.routes[0], { match: { uri: [...DRUPAL_PROFILE.deny] }, action: { return: 404 } });
  }
  assert.equal(DRUPAL_PROFILE.deny.length, 32);
  assert.equal(DRUPAL_PROFILE.deny[0], '!*/.well-known/*');
});

test('profile: nginx deny steps follow; identical patterns are written once', () => {
  // own/profile.conf: "location /vendor/" is also in the recipe list.
  assert.deepEqual(own.config.routes[1], { match: { uri: '~\\.yml$' }, action: { return: 404 } });
  const all = own.config.routes.flatMap((s) => (s.match ? [].concat(s.match.uri) : []));
  assert.equal(all.filter((u) => u === '/vendor/*').length, 1);
  const line = lineOf(fixture('own/profile.conf'), 'location /vendor/');
  assert.ok(own.notes.some((n) => n.line === line && /also in the deny list of profile drupal/.test(n.text)));
  // DDEV: its four regex denies are kept, in one step after the recipe step.
  assert.equal(ddev.config.routes[1].match.uri.length, 4);
  assert.ok(ddev.config.routes[1].match.uri.every((u) => u.startsWith('~')));
  assert.ok(has(ddev, 'One shared step would also apply the "!*/.well-known/*" exception'));
});

test('profile: notes say that the recipe patterns are case-sensitive', () => {
  assert.ok(has(ddev, 'its patterns match case-sensitively'));
  assert.ok(has(ddev, 'ignore case (3 "~(?i)" regexes) still cover case variants'));
  assert.ok(has(own, 'No deny pattern kept from nginx ignores case'));
});

test('profile: a note names the list used and what DDEV drupal.json leaves out', () => {
  const n = bench.notes.find((x) => x.text.includes('the PHP route uses the PHP entry points of'));
  assert.ok(n);
  assert.match(n.text, /howto\/drupal\.rst/);
  for (const u of ['/core/authorize.php', '/core/core.api.php', '/core/globals.api.php', '/core/modules/statistics/statistics.php']) {
    assert.ok(n.text.includes(`leaves out`) && n.text.split('leaves out')[1].includes(u), u);
  }
});

test('profile: the share and fallback from nginx are kept', () => {
  const last = bench.config.routes[bench.config.routes.length - 1];
  assert.deepEqual(last.action, { share: '/app/web$uri', fallback: { pass: 'applications/drupal/index' } });
  assert.ok(has(bench, 'are kept as converted from nginx'));
  // rules.conf: the front controller is app.php; the profile keeps it.
  const r = rules.config.routes[rules.config.routes.length - 1];
  assert.equal(r.action.fallback.pass, 'applications/drupal/app');
});

test('profile: without a front controller in nginx, the profile adds one', () => {
  const last = own.config.routes[own.config.routes.length - 1];
  assert.deepEqual(last.action, { share: '/srv/drupal/web$uri', fallback: { pass: 'applications/drupal/index' } });
  assert.deepEqual(own.config.applications.drupal.targets.index, { root: '/srv/drupal/web/', script: 'index.php' });
  assert.ok(has(own, 'nginx has no front controller. The profile adds "fallback"'));
});

test('profile: without a PHP location, the profile adds the direct target', () => {
  assert.deepEqual(own.config.applications.drupal.targets.direct, { root: '/srv/drupal/web/' });
  assert.ok(has(own, 'no location passes PHP to FastCGI. The profile adds'));
});

test('profile: the PHP step keeps the response headers of the nginx PHP location', () => {
  const i = stepWith(rules, '/index.php');
  assert.deepEqual(rules.config.routes[i].action.response_headers, { 'X-Frame-Options': 'SAMEORIGIN' });
});

test('profile: the recipe steps answer 404 with --deny-status 403', () => {
  const r = convertPair('own/profile.conf', null, { ...P, denyStatus: 403 });
  assert.deepEqual(r.config.routes[0].action, { return: 404 });
  assert.deepEqual(r.config.routes[1].action, { return: 403 });
  assert.ok(has(r, 'changes the steps from "deny all;"'));
});

test('profile: each change of the profile is a note', () => {
  const noProfile = convertPair('own/profile.conf', null, {});
  assert.equal(noProfile.notes.filter((n) => /profile/i.test(n.text)).length, 0);
  const texts = own.notes.map((n) => n.text);
  for (const t of [
    'also in the deny list of profile drupal', // dedupe
    'adds the deny list of', // deny list first
    'the PHP route uses the PHP entry points', // allow-list
    'adds the step ["!/index.php"', // other .php
    'puts its PHP steps right after the deny list', // order
    'The profile adds "fallback"', // front controller
    'The profile adds the PHP entry points step and the "direct" target',
  ]) assert.ok(texts.some((x) => x.includes(t)), t);
  assert.ok(has(own, '0: deny list of the profile (added)'));
});

test('profile: no profile is the default; an unknown profile is an error', () => {
  const plain = convertPair('bench/nginx.conf', 'bench/php-fpm.conf');
  assert.equal(stepWith(plain, '/core/authorize.php'), -1);
  const bad = convertPair('bench/nginx.conf', 'bench/php-fpm.conf', { profile: 'wordpress' });
  assert.equal(bad.config, null);
  assert.match(bad.errors[0].message, /no profile "wordpress"/);
});

test('default application name is drupal', () => {
  const r = convertPair('own/clean.conf', 'own/clean-pool.conf');
  assert.deepEqual(Object.keys(r.config.applications), ['drupal']);
});

test('profile: a recipe pattern that nginx denies with another status keeps that status', () => {
  // --deny-status 403: /vendor/* leaves step 0 and stays in the nginx step.
  const r403 = convertPair('own/profile.conf', null, { ...P, denyStatus: 403 });
  const step0 = r403.config.routes[0];
  assert.deepEqual(step0.action, { return: 404 });
  assert.ok(!step0.match.uri.includes('/vendor/*'));
  const i = stepWith(r403, '/vendor/*');
  assert.ok(i > 0);
  assert.deepEqual(r403.config.routes[i].action, { return: 403 });
  assert.ok(has(r403, 'the nginx step keeps its status'));

  // return 410 in nginx: the same.
  const nginx = 'server {\n    listen 8082;\n    root /srv/w;\n    location /vendor/ {\n        return 410;\n    }\n}\n';
  const r410 = convert({ nginx, options: P });
  assert.ok(!r410.config.routes[0].match.uri.includes('/vendor/*'));
  assert.deepEqual(r410.config.routes[stepWith(r410, '/vendor/*')].action, { return: 410 });

  // The same status (404): written once, in step 0.
  assert.ok(own.config.routes[0].match.uri.includes('/vendor/*'));
  assert.equal(stepWith(own, '/vendor/*'), 0);
});
