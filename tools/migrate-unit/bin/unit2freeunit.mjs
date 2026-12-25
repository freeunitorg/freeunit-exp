#!/usr/bin/env node
// SPDX-License-Identifier: Apache-2.0
//
// NGINX Unit config -> list of what changes in FreeUnit.
// It does not change the config.  Exit codes: see USAGE.

import { readFileSync } from 'node:fs';
import { checkUnitConfig, TARGET } from '../src/check.js';

const USAGE = `Usage: unit2freeunit --from VERSION [--json] CONFIG.json

Lists what changes for an NGINX Unit config in FreeUnit ${TARGET}.
CONFIG.json is the answer of GET /config (or of GET /). "-" is stdin.

Options:
  --from VERSION  the version that runs now, for example 1.34.2 (required)
  --json          print the result as JSON
  --help          print this text

Exit codes:
  0  nothing in the config is affected
  1  usage, file or JSON error
  2  some behaviour or default changes; read the list
  3  FreeUnit refuses a value in the config; correct it before the upgrade
`;

function fail(message) {
  process.stderr.write(`unit2freeunit: ${message}\n`);
  process.exit(1);
}

let from;
let file;
let asJson = false;
const argv = process.argv.slice(2);
while (argv.length) {
  const arg = argv.shift();
  if (arg === '--help' || arg === '-h') { process.stdout.write(USAGE); process.exit(0); }
  if (arg === '--json') asJson = true;
  else if (arg === '--from') from = argv.shift();
  else if (arg.startsWith('--from=')) from = arg.slice(7);
  else if (arg !== '-' && arg.startsWith('-')) fail(`unknown option "${arg}". See --help.`);
  else if (file !== undefined) fail('only one config file. See --help.');
  else file = arg;
}
if (!from) fail('--from VERSION is required. "unitd --version" prints it.');
if (!file) fail('a config file is required. See --help.');

let bytes;
try { bytes = readFileSync(file === '-' ? 0 : file); } catch (e) { fail(`cannot read ${file}: ${e.code || e.message}`); }
let text;
try {
  text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
} catch {
  fail(`${file} is not valid UTF-8. FreeUnit refuses such a config since 1.37.0.`);
}
let config;
try { config = JSON.parse(text); } catch (e) { fail(`${file} is not JSON: ${e.message}`); }
// GET / answers {"certificates": ..., "config": ..., "status": ...}.
if (config?.config && !config.listeners) config = config.config;

let res;
try { res = checkUnitConfig(config, from); } catch (e) { fail(e.message); }
const refused = res.findings.filter((f) => f.level === 'refused');
const changed = res.findings.filter((f) => f.level === 'changed');

if (asJson) {
  process.stdout.write(`${JSON.stringify({ from, to: TARGET, ...res }, null, 2)}\n`);
} else {
  const START = {
    lost: 'An upgrade in place starts with NO config.',
    kept: 'An upgrade in place keeps the old value with a warning, but the control API refuses updates.',
  };
  const out = [`From ${from} to FreeUnit ${TARGET}`];
  const show = (title, items) => {
    out.push('', `${title} (${items.length})`);
    for (const f of items) {
      out.push(`  ${f.path}  [${f.since ? `since ${f.since}` : 'each version'}]`, `      ${f.text}`);
      if (f.atStart) out.push(`      ${START[f.atStart]}`);
      out.push(`      -> ${f.fix}`);
    }
  };
  show('Refused by FreeUnit', refused);
  show('Works in another way', changed);
  out.push('', `Not in the config (${res.outside.length})`);
  for (const o of res.outside) out.push(`  [since ${o.since}] ${o.text}`);
  out.push('', ...res.notes.map((n) => `Note: ${n}`));
  process.stdout.write(`${out.join('\n')}\n`);
}
process.exitCode = refused.length ? 3 : changed.length ? 2 : 0;
