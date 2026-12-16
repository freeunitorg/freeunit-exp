// SPDX-License-Identifier: Apache-2.0
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseNginx, tokenize, ParseError, parseFpm, FpmParseError, convert } from '../src/index.js';
import { fixture } from './helpers.mjs';
import { nginxTimeSeconds, nginxSizeBytes, fpmTimeSeconds } from '../src/units.js';

test('nginx: blocks, directives and line numbers', () => {
  const t = parseNginx('server {\n  listen 80;\n  location / {\n    try_files $uri =404;\n  }\n}\n');
  assert.equal(t[0].name, 'server');
  assert.equal(t[0].block[0].line, 2);
  assert.deepEqual(t[0].block[1].args, ['/']);
  assert.deepEqual(t[0].block[1].block[0], { name: 'try_files', args: ['$uri', '=404'], line: 4 });
});

test('nginx: quoted strings keep regex backslashes and drop quote escapes', () => {
  const t = parseNginx(`location ~ '\\.php$|^/update.php' { add_header X "a \\"b\\" c"; }`);
  assert.deepEqual(t[0].args, ['~', '\\.php$|^/update.php']);
  assert.deepEqual(t[0].block[0].args, ['X', 'a "b" c']);
});

test('nginx: "#" starts a comment only at the start of a word', () => {
  const t = parseNginx('location ~ /#[^/]*#$ { deny all; } # comment ; {\nlisten 80;');
  assert.deepEqual(t[0].args, ['~', '/#[^/]*#$']);
  assert.equal(t[1].name, 'listen');
  assert.equal(t[1].line, 2);
});

test('nginx: ${var} braces stay in the word', () => {
  assert.deepEqual(tokenize('set $a ${b}c;').map((x) => x.value), ['set', '$a', '${b}c', ';']);
});

test('nginx: the bench and DDEV files parse', () => {
  assert.equal(parseNginx(fixture('bench/nginx.conf'))[0].name, 'server');
  assert.equal(parseNginx(fixture('ddev/nginx-site-drupal11.conf'))[0].block.length > 20, true);
});

test('nginx: errors carry the line', () => {
  assert.throws(() => parseNginx('server {\n listen 80;\n'), (e) => e instanceof ParseError && e.line === 1);
  assert.throws(() => parseNginx('listen 80'), ParseError);
  assert.throws(() => parseNginx('}\n'), ParseError);
  assert.throws(() => parseNginx('a "b;\n'), ParseError);
});

test('convert: a parse error gives errors and no config', () => {
  const r = convert({ nginx: 'server {\n listen 80;\n' });
  assert.equal(r.config, null);
  assert.equal(r.errors[0].line, 1);
  assert.equal(convert({ nginx: 'listen 80;' }).errors[0].message, 'No "server { ... }" block found.');
});

test('fpm: sections, comments, quotes, array keys', () => {
  const p = parseFpm('; c\n[www]\npm = static ; inline\nphp_admin_value[error_log] = "/var/log/a;b.log"\n#x\nenv[A] = b\n');
  assert.equal(p.sections[0].name, 'www');
  assert.deepEqual(p.sections[0].entries.map((e) => [e.key, e.value, e.line]), [
    ['pm', 'static', 3], ['php_admin_value[error_log]', '/var/log/a;b.log', 4], ['env[A]', 'b', 6],
  ]);
});

test('fpm: the DDEV pool parses; a bad line is an error with its line', () => {
  const p = parseFpm(fixture('ddev/www.conf'));
  assert.equal(p.sections.length, 1);
  assert.throws(() => parseFpm('[www]\nnot a setting\n'), (e) => e instanceof FpmParseError && e.line === 2);
});

test('fpm: $pool is replaced by the pool name', () => {
  const r = convert({ nginx: 'server { listen 80; root /r; location ~ \\.php$ { fastcgi_pass x; } }', fpm: '[site]\npm = static\npm.max_children = 1\nchdir = /srv/$pool\n' });
  assert.equal(r.config.applications.drupal.working_directory, '/srv/site');
});

test('units', () => {
  assert.equal(nginxTimeSeconds('10m'), 600);
  assert.equal(nginxTimeSeconds('1h30m'), 5400);
  assert.equal(nginxTimeSeconds('30'), 30);
  assert.equal(nginxTimeSeconds('500ms'), null);
  assert.equal(nginxSizeBytes('8m'), 8388608);
  assert.equal(nginxSizeBytes('16K'), 16384);
  assert.equal(nginxSizeBytes('1x'), null);
  assert.equal(fpmTimeSeconds('2m'), 120);
  assert.equal(fpmTimeSeconds('30s'), 30);
});

test('convert: the result has only plain JSON data', () => {
  const r = convert({ nginx: fixture('bench/nginx.conf'), fpm: fixture('bench/php-fpm.conf') });
  assert.deepEqual(JSON.parse(JSON.stringify(r)), r);
  for (const n of r.notConverted) assert.deepEqual(Object.keys(n), ['source', 'line', 'directive', 'reason']);
});
