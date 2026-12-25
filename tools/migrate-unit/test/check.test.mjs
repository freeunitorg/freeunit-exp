// SPDX-License-Identifier: Apache-2.0
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { checkUnitConfig, TARGET } from '../src/check.js';

const path = (p) => fileURLToPath(new URL(p, import.meta.url));
const load = (name) => JSON.parse(readFileSync(path(`fixtures/${name}.json`), 'utf8'));
const check = (name, from = '1.35.0') => checkUnitConfig(load(name), from).findings;
const lines = (findings) => findings.map((f) => `${f.id} ${f.path}`).sort();

const REFUSED = {
  'refused-cgroup-nul': 'cgroup-nul /applications/app/isolation/cgroup/path',
  'refused-compression-empty': 'compression-empty /settings/http/compression/compressors',
  'refused-empty-php-ini': 'empty-string /applications/app/options/file',
  'refused-empty-stderr': 'empty-string /applications/app/stderr',
  'refused-empty-working-directory': 'empty-string /applications/app/working_directory',
  'refused-header-control-char': 'header-control-char /routes/0/action/response_headers/X-Note',
  'refused-header-length': 'header-length /routes/0/action/response_headers/content-length',
  'refused-header-name': 'header-name /routes/main/0/action/fallback/response_headers/X Cache',
  'refused-host-wildcard': 'host-wildcard /routes/0/match/host/1',
  'refused-index-nul': 'index-nul /routes/0/action/index',
  'refused-limits-requests': 'number-range /applications/app/limits/requests',
  'refused-limits-shm': 'number-range /applications/app/limits/shm',
  'refused-limits-timeout': 'number-range /applications/app/limits/timeout',
  'refused-nul-access-log': 'empty-string /access_log',
  'refused-nul-stdout': 'empty-string /applications/app/stdout',
  'refused-rootfs': 'rootfs /applications/app/isolation/rootfs',
  'refused-size': 'number-range /settings/http/max_body_size',
  'refused-timeout': 'number-range /settings/http/send_timeout',
  'refused-websocket': 'number-range /settings/http/websocket/read_timeout',
};

for (const [name, want] of Object.entries(REFUSED)) {
  test(name, () => {
    assert.deepEqual(lines(check(name).filter((f) => f.level === 'refused')), [want]);
  });
}

test('a config with nothing to report', () => {
  assert.deepEqual(check('clean'), []);
});

test('changes that FreeUnit accepts', () => {
  assert.deepEqual(lines(check('changed')), [
    'access-log-secret /access_log/format',
    'host-punycode /routes/main/0/match/host',
    'idle-timeout-default /settings/http/idle_timeout',
    'limits-timeout-queue /applications/shop/limits/timeout',
    'listen-threads-default /settings/listen_threads',
    'pass-variable /listeners/127.0.0.1:18081/pass',
    'rewrite-no-slash /routes/main/1/action/rewrite',
    'rewrite-variable /routes/main/0/action/rewrite',
    'rewrite-variable /routes/main/1/action/rewrite',
    'types-svgz /routes/main/3/action/types/0',
  ]);
});

test('other modules, telemetry and compression', () => {
  assert.deepEqual(lines(check('other-modules')), [
    'compression-unknown-length /settings/http/compression',
    'empty-string /applications/py/home',
    'external-rebuild /applications/node/type',
    'java-paths /applications/java/type',
    'number-range /settings/http/compression/compressors/0/min_length',
    'number-range /settings/http/compression/compressors/1/level',
    'telemetry-batch-size /settings/telemetry/batch_size',
    'telemetry-integers /settings/telemetry',
    'telemetry-parent /settings/telemetry',
    'telemetry-service-name /settings/telemetry',
    'wasm-outbound-http /applications/wasm/type',
  ]);
});

test('--from hides changes that the running version already has', () => {
  assert.deepEqual(lines(check('changed', '1.37.2')), [
    'pass-variable /listeners/127.0.0.1:18081/pass',
    'rewrite-no-slash /routes/main/1/action/rewrite',
    'rewrite-variable /routes/main/0/action/rewrite',
    'rewrite-variable /routes/main/1/action/rewrite',
  ]);
  assert.deepEqual(check('changed', TARGET), []);
  assert.throws(() => check('clean', '9.0.0'), RangeError);
  assert.throws(() => check('clean', '1.35'), TypeError);
});

test('a version before 1.35.0 gets a note: the list starts there', () => {
  assert.match(checkUnitConfig(load('clean'), '1.32.1').notes[0], /1\.32\.1 and 1\.35\.0/);
});

const cli = (args, input) => spawnSync(process.execPath, [path('../bin/unit2freeunit.mjs'), ...args], { encoding: 'utf8', input });
const file = (name) => path(`fixtures/${name}.json`);

test('CLI exit codes', () => {
  assert.equal(cli(['--from', '1.35.0', file('clean')]).status, 0);
  assert.equal(cli(['--from', '1.35.0', file('changed')]).status, 2);
  const r = cli(['--from', '1.35.0', file('refused-rootfs')]);
  assert.equal(r.status, 3);
  assert.match(r.stdout, /\/applications\/app\/isolation\/rootfs {2}\[since 1\.36\.0\]/);
  assert.match(r.stdout, /starts with NO config/);
});

test('CLI input errors exit with 1', () => {
  assert.match(cli([file('clean')]).stderr, /--from VERSION is required/);
  for (const [input, re] of [
    ['{', /is not JSON/], ['[]', /not a JSON object/],
    [Buffer.from([0x7b, 0x22, 0xff, 0x22, 0x3a, 0x31, 0x7d]), /not valid UTF-8/],
  ]) {
    const r = cli(['--from', '1.35.0', '-'], input);
    assert.equal(r.status, 1);
    assert.match(r.stderr, re);
  }
});

test('CLI reads the answer of GET / and prints JSON', () => {
  const input = JSON.stringify({ certificates: {}, config: load('changed'), status: {} });
  const r = cli(['--from=1.35.0', '--json', '-'], input);
  assert.equal(r.status, 2);
  assert.equal(JSON.parse(r.stdout).findings.length, 10);
});
