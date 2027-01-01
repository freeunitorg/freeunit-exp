// SPDX-License-Identifier: Apache-2.0
//
// Every directive of the "not converted" list (plan section 3.7) must land
// in notConverted, with its line number.  The fixtures mark each such line
// with a comment "3.7: NAME".
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { convertPair, fixture, markedLines } from './helpers.mjs';

// Plan section 3.7, item by item.
const NGINX_ITEMS = [
  'rewrite', 'if', 'map', 'set', 'auth_basic', 'limit_req', 'limit_conn',
  'error_page', 'internal', 'X-Accel-Redirect', 'fastcgi_cache', 'proxy_cache',
  'fastcgi_buffers', 'fastcgi_intercept_errors', 'include', 'ssl', 'http2',
  'http3', 'sendfile', 'open_file_cache', 'log_format', 'log_not_found',
  'access_log off', 'fastcgi_param with variables',
];
const POOL_ITEMS = [
  'listen', 'pm.status_path', 'ping.path', 'slowlog', 'request_slowlog_timeout',
  'security.limit_extensions', 'chroot', 'rlimit_', 'catch_workers_output',
  'pm.start_servers', 'pm.max_spare_servers',
];

const nginxText = fixture('own/not-converted.conf');
const poolText = fixture('own/not-converted-pool.conf');
const nginxMarks = markedLines(nginxText, /#\s*3\.7:\s*(.+)$/);
const poolMarks = markedLines(poolText, /;\s*3\.7:\s*(.+)$/);
const res = convertPair('own/not-converted.conf', 'own/not-converted-pool.conf');

test('the fixtures cover every 3.7 item', () => {
  assert.deepEqual([...new Set(nginxMarks.map((m) => m.name))].sort(), [...NGINX_ITEMS].sort());
  assert.deepEqual([...new Set(poolMarks.map((m) => m.name))].sort(), [...POOL_ITEMS].sort());
});

for (const [file, marks] of [['not-converted.conf', nginxMarks], ['not-converted-pool.conf', poolMarks]]) {
  for (const m of marks) {
    test(`3.7 ${m.name} (${file}:${m.line}) is in notConverted`, () => {
      const hit = res.notConverted.find((n) => n.source === file && n.line === m.line);
      assert.ok(hit, `no notConverted entry for ${file}:${m.line}`);
      assert.ok(hit.reason.length > 10, 'the entry has a reason');
      assert.ok(hit.directive.length > 0, 'the entry names the directive');
    });
  }
}

test('no 3.7 value leaks into the config', () => {
  const json = JSON.stringify(res.config);
  for (const s of ['htpasswd', '404.html', 'zone=one', 'X-Accel', 'php-slow', '/ping', '/status', 'TLSv1.3']) {
    assert.ok(!json.includes(s), `config contains ${s}`);
  }
});

test('the bench and DDEV pairs report their 3.7 directives too', () => {
  const bench = convertPair('bench/nginx.conf', 'bench/php-fpm.conf');
  const listed = (r, file, needle) => r.notConverted.some((n) => n.source === file && n.directive.startsWith(needle));
  assert.ok(listed(bench, 'nginx.conf', 'log_not_found'));
  assert.ok(listed(bench, 'nginx.conf', 'fastcgi_param SCRIPT_FILENAME'));
  assert.ok(listed(bench, 'php-fpm.conf', 'security.limit_extensions'));
  const ddev = convertPair('ddev/nginx-site-drupal11.conf', 'ddev/www.conf');
  for (const d of ['include /etc/nginx/monitoring.conf', 'ssl_certificate ', 'if (', 'fastcgi_buffers', 'fastcgi_pass_header X-Accel-Redirect', 'sendfile']) {
    assert.ok(listed(ddev, 'nginx-site-drupal11.conf', d), d);
  }
  for (const d of ['listen =', 'pm.start_servers', 'pm.max_spare_servers', 'pm.status_path', 'catch_workers_output']) {
    assert.ok(listed(ddev, 'www.conf', d), d);
  }
});
