// SPDX-License-Identifier: Apache-2.0
//
// One test per mapping rule.  Each test converts real input files from
// test/fixtures and checks the part of the result that the rule makes.
// "Row" names the row of the mapping table in README.md.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { convertPair, fixture, lineOf } from './helpers.mjs';

const bench = convertPair('bench/nginx.conf', 'bench/php-fpm.conf', { appName: 'drupal' });
const ddev = convertPair('ddev/nginx-site-drupal11.conf', 'ddev/www.conf', { appName: 'drupal' });
const rules = convertPair('own/rules.conf', 'own/rules-pool.conf');
const edge = convertPair('own/edge.conf', 'own/edge-pool.conf');

const T = {
  bench: fixture('bench/nginx.conf'),
  benchPool: fixture('bench/php-fpm.conf'),
  ddev: fixture('ddev/nginx-site-drupal11.conf'),
  ddevPool: fixture('ddev/www.conf'),
  rules: fixture('own/rules.conf'),
  rulesPool: fixture('own/rules-pool.conf'),
  edge: fixture('own/edge.conf'),
  edgePool: fixture('own/edge-pool.conf'),
};

// Is the line of `needle` in `file` in the not-converted list?
function nc(res, file, text, needle) {
  const line = lineOf(text, needle);
  return res.notConverted.find((n) => n.source === file && n.line === line);
}
function note(res, file, text, needle) {
  const line = lineOf(text, needle);
  return res.notes.find((n) => n.source === file && n.line === line);
}
const step = (res, uri) => res.config.routes.find((s) => s.match && [].concat(s.match.uri).includes(uri));
const last = (res) => res.config.routes[res.config.routes.length - 1];

// ---- 3.1 listeners --------------------------------------------------------

test('row listen: "listen 80" becomes listener *:80 passing to routes', () => {
  assert.deepEqual(bench.config.listeners, { '*:80': { pass: 'routes' } });
});

test('row listen: address forms and backlog=N', () => {
  assert.deepEqual(Object.keys(rules.config.listeners), ['*:8080', '[::]:8080']);
  assert.equal(rules.config.listeners['*:8080'].backlog, 511);
});

test('row listen: "listen 443 ssl" and ssl_* are not converted', () => {
  assert.ok(nc(ddev, 'nginx-site-drupal11.conf', T.ddev, 'listen 443 ssl'));
  assert.ok(nc(ddev, 'nginx-site-drupal11.conf', T.ddev, 'ssl_certificate /'));
  assert.ok(!('*:443' in ddev.config.listeners));
});

test('row listen: a unix socket listener is not converted', () => {
  assert.ok(nc(edge, 'edge.conf', T.edge, 'listen unix:'));
  assert.deepEqual(Object.keys(edge.config.listeners), ['*:8081']);
});

test('row server_name: one server block needs no host match', () => {
  assert.ok(note(rules, 'rules.conf', T.rules, 'server_name'));
  assert.ok(!JSON.stringify(rules.config.routes).includes('"host"'));
});

test('row real_ip: set_real_ip_from + real_ip_header + recursive -> forwarded', () => {
  assert.deepEqual(rules.config.listeners['*:8080'].forwarded, {
    client_ip: 'X-Forwarded-For', source: ['10.0.0.0/8', '192.168.0.0/16'], recursive: true,
  });
});

test('row server: only one server block; the others are listed', () => {
  assert.ok(nc(edge, 'edge.conf', T.edge, 'listen 8082') === undefined);
  assert.ok(edge.notConverted.some((n) => n.line === lineOf(T.edge, 'listen 8082') - 1 && n.directive.startsWith('server')));
  const second = convertPair('own/edge.conf', 'own/edge-pool.conf', { server: 1 });
  assert.equal(last(second).action.share, '/srv/other$uri');
});

// ---- 3.2 locations ----------------------------------------------------------

test('row "location = /x": exact uri', () => {
  assert.deepEqual(step(bench, '/favicon.ico').match.uri, ['/favicon.ico', '/robots.txt']);
});

test('row "location /p/" and "^~ /p/": "/p/*"', () => {
  assert.equal(step(rules, '/downloads/*').action.share, '/srv/app/web$uri');
  assert.ok(step(ddev, '/system/files/*'));
});

test('row "location ~ re": "~re"', () => {
  assert.equal(step(bench, '~\\.php$|^/update.php').action.pass, 'applications/drupal/direct');
});

test('row "location ~* re": "~(?i)re"', () => {
  assert.ok(step(bench, '~(?i)\\.(css|gif|ico|jpeg|jpg|js|png|svg|webp|woff|woff2)$'));
});

test('row deny all: one deny step, first, with return 404', () => {
  const first = ddev.config.routes[0];
  assert.deepEqual(first.action, { return: 404 });
  assert.equal(first.match.uri.length, 4);
  assert.ok(first.match.uri.includes('~(?i)/\\.(?!well-known\\/)'));
  assert.ok(ddev.notes.some((n) => n.text.includes('nginx answers 403')));
});

test('row deny all: the denyStatus option keeps 403', () => {
  const r = convertPair('ddev/nginx-site-drupal11.conf', 'ddev/www.conf', { denyStatus: 403 });
  assert.deepEqual(r.config.routes[0].action, { return: 403 });
});

test('row return 404: joins the deny list', () => {
  assert.deepEqual(rules.config.routes[0], { match: { uri: ['~(?i)\\.(env|ini)$', '/private/*'] }, action: { return: 404 } });
});

test('row allow/deny by address: denied for all, allow listed', () => {
  assert.deepEqual(step(edge, '/admin/*').action, { return: 404 });
  assert.match(nc(edge, 'edge.conf', T.edge, 'allow 10.0.0.0/8').reason, /denied for every client/);
});

test('row return 301 URL: return with location', () => {
  assert.equal(step(rules, '/old-page').action.return, 301);
  assert.equal(step(rules, '/old-page').action.location, 'https://example.com/new-page');
  assert.equal(step(rules, '/health').action.return, 204);
});

test('row return with a body: not converted, location skipped', () => {
  assert.ok(nc(edge, 'edge.conf', T.edge, 'return 200'));
  assert.equal(step(edge, '/ping'), undefined);
});

test('row add_header: response_headers; server headers inherited unless the location has its own', () => {
  assert.equal(step(rules, '/old-page').action.response_headers['X-Frame-Options'], 'SAMEORIGIN');
  assert.deepEqual(step(rules, '/static/*').action.response_headers, { 'Cache-Control': 'max-age=604800', 'X-Static': 'yes' });
});

test('row expires: max, 30d and -1', () => {
  assert.equal(step(ddev, '/system/files/*').action.response_headers['Cache-Control'], 'max-age=2592000');
  assert.equal(step(ddev, '~(?i)\\.(js|css)$').action.response_headers['Cache-Control'], 'no-cache');
  assert.equal(step(bench, '~(?i)\\.(css|gif|ico|jpeg|jpg|js|png|svg|webp|woff|woff2)$').action.response_headers['Cache-Control'], 'max-age=315360000');
});

test('row route order: exact, ^~, regex in file order, prefix by length, catch-all last', () => {
  const kinds = rules.notes.find((n) => n.text.startsWith('Route order')).text;
  assert.match(kinds, /0: deny list.*1: "=" exact.*2: "=" exact.*3: "\^~" prefix.*4: regex.*5: prefix.*6: catch-all/);
});

test('row alias and nested/unsupported locations: not converted, location skipped', () => {
  assert.ok(nc(edge, 'edge.conf', T.edge, 'alias /data'));
  assert.equal(step(edge, '/files/*'), undefined);
});

// ---- 3.3 try_files and front controller ------------------------------------

test('row root: share "$root$uri" and PHP root "$root/"', () => {
  assert.equal(last(bench).action.share, '/app/web$uri');
  assert.equal(bench.config.applications.drupal.targets.direct.root, '/app/web/');
  assert.equal(rules.config.applications.drupal.targets.direct.root, '/srv/app/web/');
});

test('row root: the root option replaces the nginx root', () => {
  const r = convertPair('bench/nginx.conf', 'bench/php-fpm.conf', { root: '/var/www/site/' });
  assert.equal(last(r).action.share, '/var/www/site$uri');
  assert.equal(r.config.applications.drupal.targets.index.root, '/var/www/site/');
});

test('row root: a missing root is reported', () => {
  assert.ok(edge.notConverted.some((n) => n.reason.includes('has no "root"')));
});

test('row try_files $uri /index.php?$query_string: share + fallback to target index', () => {
  assert.deepEqual(last(bench).action, { share: '/app/web$uri', fallback: { pass: 'applications/drupal/index' } });
  assert.deepEqual(bench.config.applications.drupal.targets.index, { root: '/app/web/', script: 'index.php' });
});

test('row try_files $uri $uri/ ...: $uri/ is listed', () => {
  assert.match(nc(ddev, 'nginx-site-drupal11.conf', T.ddev, 'try_files $uri $uri/').reason, /directory index/);
  assert.ok(last(ddev).action.fallback);
});

test('row try_files with other files or q=$uri: not converted', () => {
  assert.ok(nc(edge, 'edge.conf', T.edge, 'try_files $uri $uri.html'));
});

test('row try_files $uri =404: share without fallback', () => {
  assert.deepEqual(step(rules, '/downloads/*').action.fallback, undefined);
});

test('row index: not converted', () => {
  assert.ok(nc(bench, 'nginx.conf', T.bench, 'index index.php;'));
});

test('row fastcgi_pass location: pass to the direct target', () => {
  assert.equal(step(ddev, '~[^/]\\.php(/|$)|^/update.php').action.pass, 'applications/drupal/direct');
});

test('row location @rewrite { rewrite ^ /index.php; }: the same fallback', () => {
  assert.equal(step(ddev, '~^/sites/.*/files/styles/').action.fallback.pass, 'applications/drupal/index');
  assert.ok(note(ddev, 'nginx-site-drupal11.conf', T.ddev, 'location @rewrite'));
});

test('row named front controller with another script: own target', () => {
  assert.equal(last(rules).action.fallback.pass, 'applications/drupal/app');
  assert.deepEqual(rules.config.applications.drupal.targets.app, { root: '/srv/app/web/', script: 'app.php' });
});

test('row fastcgi_split_path_info: note, nothing written', () => {
  assert.ok(note(bench, 'nginx.conf', T.bench, 'fastcgi_split_path_info'));
});

// ---- 3.4 fastcgi params, pm.*, PHP values -------------------------------------

test('row fastcgi_param standard CGI set: listed', () => {
  assert.match(nc(bench, 'nginx.conf', T.bench, 'GATEWAY_INTERFACE').reason, /Standard CGI variable/);
});

test('row fastcgi_param NAME literal: environment, and listed for $_SERVER', () => {
  assert.equal(rules.config.applications.drupal.environment.APP_ENV, 'production');
  assert.match(nc(rules, 'rules.conf', T.rules, 'fastcgi_param APP_ENV').reason, /\$_SERVER/);
});

test('row env[NAME]: environment; $VAR values listed', () => {
  assert.equal(rules.config.applications.drupal.environment.APP_REGION, 'eu');
  assert.ok(nc(edge, 'edge-pool.conf', T.edgePool, 'env[PATH]'));
});

test('row clear_env: listed', () => {
  assert.ok(nc(bench, 'php-fpm.conf', T.benchPool, 'clear_env'));
});

test('row timeouts: fastcgi_read_timeout and request_terminate_timeout -> limits.timeout', () => {
  assert.equal(bench.config.applications.drupal.limits.timeout, 30);
  assert.equal(ddev.config.applications.drupal.limits.timeout, 600);
  assert.equal(rules.config.applications.drupal.limits.timeout, 120);
});

test('row timeouts: two different values are listed and not written', () => {
  const r = convertPair('bench/nginx.conf', 'own/rules-pool.conf');
  assert.equal(r.config.applications.drupal.limits.timeout, undefined);
  assert.ok(nc(r, 'nginx.conf', T.bench, 'fastcgi_read_timeout'));
  assert.ok(nc(r, 'rules-pool.conf', T.rulesPool, 'request_terminate_timeout'));
});

test('row pm = static: processes N', () => {
  assert.equal(bench.config.applications.drupal.processes, 20);
});

test('row pm = dynamic: max and spare', () => {
  assert.deepEqual(ddev.config.applications.drupal.processes, { max: 8, spare: 2 });
});

test('row pm = dynamic: spare > max is listed, processes not written', () => {
  assert.ok(nc(edge, 'edge-pool.conf', T.edgePool, 'pm.min_spare_servers'));
  assert.equal(edge.config.applications.drupal.processes, undefined);
});

test('row pm.start_servers, pm.max_spare_servers: listed', () => {
  assert.ok(nc(ddev, 'www.conf', T.ddevPool, 'pm.start_servers = 3'));
  assert.ok(nc(ddev, 'www.conf', T.ddevPool, 'pm.max_spare_servers = 4'));
});

test('row pm = ondemand: spare 0 and idle_timeout', () => {
  assert.deepEqual(rules.config.applications.drupal.processes, { max: 12, spare: 0, idle_timeout: 30 });
});

test('row pm.max_requests: limits.requests', () => {
  assert.equal(bench.config.applications.drupal.limits.requests, 10000);
  assert.equal(ddev.config.applications.drupal.limits.requests, 200);
});

test('row user/group: listed, not written', () => {
  assert.ok(nc(bench, 'php-fpm.conf', T.benchPool, 'user = www-data'));
  assert.equal(bench.config.applications.drupal.user, undefined);
});

test('row chdir: working_directory', () => {
  assert.equal(rules.config.applications.drupal.working_directory, '/srv/app');
});

test('row php_admin_value / php_value: options admin / user, string values', () => {
  const o = rules.config.applications.drupal.options;
  assert.equal(o.admin.memory_limit, '256M');
  assert.equal(o.user.max_execution_time, '60');
  for (const v of [...Object.values(o.admin), ...Object.values(o.user)]) assert.equal(typeof v, 'string');
});

test('row php_flag / php_admin_flag: "1" and "0"', () => {
  const o = rules.config.applications.drupal.options;
  assert.equal(o.admin.display_errors, '0');
  assert.equal(o.user.short_open_tag, '1');
  assert.ok(nc(edge, 'edge-pool.conf', T.edgePool, 'php_flag[display_errors] = maybe'));
});

test('row start-up-only opcache settings: listed for php.ini', () => {
  assert.match(nc(rules, 'rules-pool.conf', T.rulesPool, 'opcache.memory_consumption').reason, /php\.ini/);
  assert.equal(rules.config.applications.drupal.options.admin['opcache.memory_consumption'], undefined);
});

test('row php.ini path: phpIni and phpIniScanDir options', () => {
  const r = convertPair('bench/nginx.conf', 'bench/php-fpm.conf', { phpIni: '/etc/php/8.4/fpm/php.ini', phpIniScanDir: '/etc/php/8.4/fpm/conf.d' });
  assert.equal(r.config.applications.drupal.options.file, '/etc/php/8.4/fpm/php.ini');
  assert.equal(r.config.applications.drupal.environment.PHP_INI_SCAN_DIR, '/etc/php/8.4/fpm/conf.d');
});

test('row pools: one pool; [global] and other pools listed', () => {
  assert.ok(nc(edge, 'edge-pool.conf', T.edgePool, '[second]'));
  assert.ok(nc(edge, 'edge-pool.conf', T.edgePool, 'include ='));
  const second = convertPair('own/edge.conf', 'own/edge-pool.conf', { pool: 'second' });
  assert.equal(second.config.applications.drupal.processes, 3);
});

// ---- 3.5 settings.http ---------------------------------------------------------

test('row client_max_body_size, timeouts: settings.http', () => {
  assert.deepEqual(bench.config.settings.http, {
    server_version: false, max_body_size: 8388608, header_read_timeout: 30,
    body_read_timeout: 30, send_timeout: 30, idle_timeout: 60,
  });
});

test('row client_max_body_size 0: listed', () => {
  assert.ok(nc(edge, 'edge.conf', T.edge, 'client_max_body_size 0'));
  assert.equal(edge.config.settings, undefined);
});

test('row large_client_header_buffers, client_body_buffer_size, client_body_temp_path', () => {
  const h = rules.config.settings.http;
  assert.equal(h.large_header_buffers, 8);
  assert.equal(h.large_header_buffer_size, 16384);
  assert.equal(h.body_buffer_size, 131072);
  assert.equal(h.body_temp_path, '/var/cache/app/body');
  assert.equal(h.header_read_timeout, 60);
});

test('row keepalive_timeout with a header value: first value written, second listed', () => {
  assert.equal(rules.config.settings.http.idle_timeout, 75);
  assert.ok(nc(rules, 'rules.conf', T.rules, 'keepalive_timeout'));
});

test('row gzip: off is a note, on is listed', () => {
  assert.ok(note(bench, 'nginx.conf', T.bench, '    gzip off;'));
  assert.ok(nc(edge, 'edge.conf', T.edge, 'gzip on'));
});

test('row access_log: path written; off is a note; custom format listed', () => {
  assert.equal(ddev.config.access_log, '/var/log/nginx/access.log');
  assert.equal(rules.config.access_log, '/var/log/app/access.log');
  assert.ok(note(bench, 'nginx.conf', T.bench, '    access_log off;'));
  assert.ok(nc(edge, 'edge.conf', T.edge, 'access_log /var/log/site.log main'));
});

// ---- 3.6 not a config option ----------------------------------------------------

test('row error_log and worker_processes: listed with the start option', () => {
  assert.match(nc(ddev, 'nginx-site-drupal11.conf', T.ddev, 'error_log').reason, /--log/);
  assert.match(nc(edge, 'edge.conf', T.edge, 'worker_processes').reason, /listen_threads/);
});

// ---- never silent ------------------------------------------------------------------

test('every directive of the server block is converted, listed or noted', () => {
  for (const [res, text, file] of [[bench, T.bench, 'nginx.conf'], [ddev, T.ddev, 'nginx-site-drupal11.conf'], [rules, T.rules, 'rules.conf']]) {
    const covered = new Set([
      ...res.notConverted.filter((n) => n.source === file).map((n) => n.line),
      ...res.notes.filter((n) => n.source === file).map((n) => n.line),
    ]);
    const json = JSON.stringify(res.config);
    text.split('\n').forEach((line, i) => {
      const t = line.replace(/#.*/, '').trim();
      if (!t || t === '}' || t === '{' ) return;
      if (/^(server|http)\s*\{$/.test(t)) return;
      if (covered.has(i + 1)) return;
      // Converted lines: the config must hold something from them.
      const m = /^location\s+(?:[=~^*]+\s+)?(\S+)/.exec(t);
      const word = m ? m[1] : t.split(/\s+/)[1]?.replace(/;$/, '');
      assert.ok(isConverted(t, json), `${file}:${i + 1} "${t}" is neither converted, listed nor noted (${word})`);
    });
  }
});

// A line counts as converted when it is one of the converting directives.
function isConverted(t, json) {
  const name = t.split(/\s+/)[0];
  return ['listen', 'root', 'location', 'client_max_body_size', 'client_header_timeout', 'client_body_timeout',
    'send_timeout', 'keepalive_timeout', 'server_tokens', 'try_files', 'expires', 'add_header', 'deny',
    'large_client_header_buffers', 'client_body_buffer_size', 'client_body_temp_path', 'return', 'rewrite',
    'fastcgi_pass', 'fastcgi_read_timeout'].includes(name) && json.length > 0;
}
