#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
//
// nginx server block + php-fpm pool -> FreeUnit JSON config.
//
// Exit codes:
//   0  converted; nothing is in the "not converted" list
//   1  usage error, file error, or parse error; no config is printed
//   2  converted, but some directives are not converted (see stderr)

import { readFileSync, writeFileSync } from 'node:fs';
import { basename } from 'node:path';
import { convert, VERSION, PROFILES } from '../src/index.js';

const USAGE = `Usage: nginx2freeunit --nginx FILE [--fpm FILE] [options]

Converts one nginx server block and one php-fpm pool to a FreeUnit config.
Prints the JSON config to stdout and the not-converted list to stderr.

Options:
  --nginx FILE        nginx file with a server block (required)
  --fpm FILE          php-fpm pool file
  --root DIR          document root to use instead of the nginx "root"
  --out FILE          write the JSON config to FILE, not to stdout
  --app NAME          application name (default: drupal)
  --profile NAME      add the route rules of a recipe; NAME: drupal
                      (PHP entry points and deny list of the Drupal how-to)
  --server N          convert server block number N, from 0 (default: 0)
  --pool NAME         convert this php-fpm pool (default: the first)
  --deny-status CODE  status for "deny all;" (default: 404, the decided
                      default; use 403 to answer as nginx does)
  --php-ini FILE      write "options": {"file": FILE} for the application
  --php-ini-scan-dir DIR
                      write environment PHP_INI_SCAN_DIR=DIR
  --report FILE       write {notConverted, notes} as JSON to FILE
  --quiet             print only the not-converted list to stderr, no notes
  --version           print the version
  --help              print this text

Exit codes:
  0  converted, nothing left over
  1  usage, file or parse error (no config printed)
  2  converted, but some directives are not converted (listed on stderr)
`;

function fail(message) {
  process.stderr.write(`nginx2freeunit: ${message}\n`);
  process.exit(1);
}

function parseArgs(argv) {
  const a = { quiet: false };
  const valued = {
    '--nginx': 'nginx', '--fpm': 'fpm', '--root': 'root', '--out': 'out',
    '--app': 'app', '--profile': 'profile', '--server': 'server', '--pool': 'pool',
    '--deny-status': 'denyStatus', '--php-ini': 'phpIni',
    '--php-ini-scan-dir': 'phpIniScanDir', '--report': 'report',
  };
  for (let i = 0; i < argv.length; i++) {
    let arg = argv[i];
    let value;
    const eq = arg.indexOf('=');
    if (arg.startsWith('--') && eq !== -1) {
      value = arg.slice(eq + 1);
      arg = arg.slice(0, eq);
    }
    if (arg === '--help' || arg === '-h') { process.stdout.write(USAGE); process.exit(0); }
    if (arg === '--version') { process.stdout.write(`${VERSION}\n`); process.exit(0); }
    if (arg === '--quiet') { a.quiet = true; continue; }
    if (!Object.hasOwn(valued, arg)) fail(`unknown option "${arg}". See --help.`);
    if (value === undefined) {
      if (i + 1 >= argv.length) fail(`${arg} needs a value.`);
      value = argv[++i];
    }
    a[valued[arg]] = value;
  }
  return a;
}

function read(file) {
  try {
    return readFileSync(file, 'utf8');
  } catch (e) {
    return fail(`cannot read ${file}: ${e.code || e.message}`);
  }
}

function where(item) {
  return item.line ? `${item.source}:${item.line}` : item.source || '-';
}

const args = parseArgs(process.argv.slice(2));
if (!args.nginx) fail('--nginx FILE is required. See --help.');

const options = { nginxName: basename(args.nginx) };
if (args.fpm) options.fpmName = basename(args.fpm);
if (args.root) options.root = args.root;
if (args.app) options.appName = args.app;
if (args.pool) options.pool = args.pool;
if (args.profile !== undefined) {
  if (!Object.hasOwn(PROFILES, args.profile)) fail(`--profile needs one of: ${Object.keys(PROFILES).join(', ')}.`);
  options.profile = args.profile;
}
if (args.phpIni) options.phpIni = args.phpIni;
if (args.phpIniScanDir !== undefined) options.phpIniScanDir = args.phpIniScanDir;
if (args.server !== undefined) {
  if (!/^\d+$/.test(args.server)) fail('--server needs a number.');
  options.server = Number(args.server);
}
if (args.denyStatus !== undefined) {
  if (!/^\d{3}$/.test(args.denyStatus)) fail('--deny-status needs a 3-digit status code.');
  options.denyStatus = Number(args.denyStatus);
}

const res = convert({
  nginx: read(args.nginx),
  fpm: args.fpm ? read(args.fpm) : undefined,
  options,
});

if (res.errors.length) {
  for (const e of res.errors) process.stderr.write(`error: ${where(e)}: ${e.message}\n`);
  process.exit(1);
}

const json = `${JSON.stringify(res.config, null, 4)}\n`;
if (args.out) {
  try { writeFileSync(args.out, json); } catch (e) { fail(`cannot write ${args.out}: ${e.code || e.message}`); }
} else {
  process.stdout.write(json);
}

if (args.report) {
  const report = { notConverted: res.notConverted, notes: res.notes };
  try { writeFileSync(args.report, `${JSON.stringify(report, null, 2)}\n`); } catch (e) { fail(`cannot write ${args.report}: ${e.code || e.message}`); }
}

const err = [];
if (res.notConverted.length) {
  err.push(`Not converted (${res.notConverted.length}). Check each one by hand:`);
  for (const n of res.notConverted) err.push(`  ${where(n)}: ${n.directive}\n      ${n.reason}`);
} else {
  err.push('Not converted: nothing.');
}
if (!args.quiet && res.notes.length) {
  err.push('', `Notes (${res.notes.length}):`);
  for (const n of res.notes) err.push(`  ${where(n)}: ${n.text}`);
}
process.stderr.write(`${err.join('\n')}\n`);
process.exit(res.notConverted.length ? 2 : 0);
