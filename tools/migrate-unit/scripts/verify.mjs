// SPDX-License-Identifier: Apache-2.0
// Compare the answers of unit2freeunit with a real unitd.  Usage:
//   node scripts/verify.mjs UNITD MODULES_DIR [--old]
//
// For each fixture in test/fixtures/:
//   1. PUT the config: 400 at the same path that the tool names, or 200;
//   2. start unitd with the config as its stored config: the config is
//      lost or kept, as the tool says;
//   3. unitd 1.37.4 and later: the log has a warning for each value that the
//      tool marks as "warned".
// With --old, UNITD is NGINX Unit 1.35.0: it must accept every config, so
// each refused value is really a change.  Run it as a normal user.
import { spawn, spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync, existsSync } from 'node:fs';
import { request } from 'node:http';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { setTimeout as sleep } from 'node:timers/promises';
import { fileURLToPath } from 'node:url';
import { checkUnitConfig, compareVersions, LAST_UNIT } from '../src/check.js';

const [unitd, modules] = process.argv.slice(2, 4).map((p) => resolve(p));
const old = process.argv.includes('--old');
const fixtures = fileURLToPath(new URL('../test/fixtures/', import.meta.url));
// These need modules or build options that the CI build does not have.
const SKIP = new Set(['other-modules.json']);
// Only root can apply these.
if (old) ['refused-rootfs.json', 'refused-cgroup-nul.json'].forEach((f) => SKIP.add(f));

const { stdout, stderr } = spawnSync(unitd, ['--version'], { encoding: 'utf8' });
const version = /version: (\d+\.\d+\.\d+)/.exec(stdout + stderr)[1];
const warns = compareVersions(version, '1.37.4') >= 0;
process.stdout.write(`unitd ${version}\n`);

const work = mkdtempSync(join(tmpdir(), 'u2f-')); // short: a socket path has a limit
const www = join(work, 'www');
mkdirSync(www);
writeFileSync(join(www, 'index.php'), '<?php echo "ok";\n');

function call(sock, method, body) {
  return new Promise((ok, no) => {
    const req = request({ socketPath: sock, path: '/config', method }, (res) => {
      let text = '';
      res.on('data', (d) => { text += d; });
      res.on('end', () => ok({ status: res.statusCode, body: JSON.parse(text) }));
    });
    req.on('error', no);
    req.end(body);
  });
}

// Start a unitd, optionally with a stored config, and run fn(socket, log).
async function withUnitd(stored, fn) {
  const dir = mkdtempSync(join(work, 'r-'));
  const sock = join(dir, 'c.sock');
  const log = join(dir, 'log');
  mkdirSync(join(dir, 'state/certs'), { recursive: true });
  if (stored) writeFileSync(join(dir, 'state/conf.json'), stored);
  const p = spawn(unitd, ['--no-daemon', '--control', `unix:${sock}`, '--pid', join(dir, 'pid'),
    '--statedir', join(dir, 'state'), '--tmpdir', dir, '--log', log, '--modulesdir', modules],
  { stdio: 'ignore' });
  const exited = new Promise((r) => { p.on('exit', r); });
  try {
    for (let i = 0; i < 100 && !existsSync(sock); i++) await sleep(50);
    return await fn(sock, log);
  } finally {
    p.kill('SIGTERM');
    await exited;
  }
}

let failed = 0;
for (const name of readdirSync(fixtures).filter((f) => f.endsWith('.json') && !SKIP.has(f)).sort()) {
  const text = readFileSync(join(fixtures, name), 'utf8').replaceAll('/var/www/app/web', www);
  const { findings } = checkUnitConfig(JSON.parse(text), LAST_UNIT);
  const allRefused = findings.filter((f) => f.level === 'refused');
  const [refused] = allRefused;
  const problems = [];
  // unitd reports only the first error, so a fixture has at most one.
  if (allRefused.length > 1) problems.push(`${allRefused.length} refused values in one fixture`);

  const put = await withUnitd(null, async (sock, log) => {
    const res = await call(sock, 'PUT', text);
    const lines = readFileSync(log, 'utf8').match(/\[warn\].*(not a valid IPv4|deprecated)/g) ?? [];
    return { ...res, warnings: lines.length };
  });
  const warned = findings.filter((f) => f.warned).length;
  if (warns && put.status === 200 && put.warnings !== warned) problems.push(`${put.warnings} warnings in the log, not ${warned}`);
  const want = refused && !old ? 400 : 200;
  if (put.status !== want) problems.push(`PUT ${put.status}, not ${want}: ${JSON.stringify(put.body)}`);
  else if (want === 400 && put.body.location?.path !== refused.path) {
    problems.push(`path ${put.body.location?.path}, not ${refused.path}`);
  }

  if (!old) {
    const start = await withUnitd(text, async (sock, log) => {
      const { body } = await call(sock, 'GET');
      return { lost: Object.keys(body.listeners ?? {}).length === 0, log: readFileSync(log, 'utf8') };
    });
    const lost = refused?.atStart === 'lost';
    if (start.lost !== lost) problems.push(`stored config ${start.lost ? 'lost' : 'kept'}`);
    if (lost !== start.log.includes('the previous configuration is invalid')) problems.push('start log');
    if (refused?.atStart === 'kept' && !start.log.includes('the restored configuration')) problems.push('no warning in the log');
  }

  process.stdout.write(`${problems.length ? 'FAIL' : 'ok  '} ${name}${refused ? ` (${refused.id}, ${refused.atStart})` : ''}\n`);
  for (const p of problems) process.stdout.write(`     ${p}\n`);
  failed += problems.length ? 1 : 0;
}
rmSync(work, { recursive: true, force: true });
process.exitCode = failed ? 1 : 0;
