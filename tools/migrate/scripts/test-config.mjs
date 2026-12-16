// SPDX-License-Identifier: Apache-2.0
// Change a config for a throwaway unitd and print it:
// - BASE (not "-"): move the listeners to 127.0.0.1:BASE, BASE+1, ...
// - LOG (not empty): write the access log to LOG.
// Usage: node test-config.mjs CONFIG.json BASE|- [LOG]
import { readFileSync } from 'node:fs';

const [file, base, log] = process.argv.slice(2);
const config = JSON.parse(readFileSync(file, 'utf8'));
if (base && base !== '-') {
  const listeners = {};
  let port = Number(base);
  for (const [addr, value] of Object.entries(config.listeners || {})) {
    process.stderr.write(`test: listener ${addr} -> 127.0.0.1:${port}\n`);
    listeners[`127.0.0.1:${port++}`] = value;
  }
  config.listeners = listeners;
}
if (log && config.access_log !== undefined) {
  process.stderr.write('test: access_log -> a temporary file\n');
  if (typeof config.access_log === 'string') config.access_log = log;
  else config.access_log.path = log;
}
process.stdout.write(`${JSON.stringify(config, null, 4)}\n`);
