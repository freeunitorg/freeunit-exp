// SPDX-License-Identifier: Apache-2.0
// Print the answer of a PUT /config, with the JSON path of an error and
// the value at that path.
// Usage: node show-answer.mjs HTTP_CODE ANSWER.json CONFIG.json
import { readFileSync } from 'node:fs';

const [code, answerFile, configFile] = process.argv.slice(2);
const text = readFileSync(answerFile, 'utf8');
let answer;
try {
  answer = JSON.parse(text);
} catch {
  process.stdout.write(`HTTP ${code}\n${text}\n`);
  process.exit(0);
}

const out = [`HTTP ${code}`];
if (answer.success) out.push(`success: ${answer.success}`);
if (answer.error) out.push(`error:   ${answer.error}`);
if (answer.detail) out.push(`detail:  ${answer.detail}`);
const loc = answer.location;
if (loc && typeof loc.path === 'string') {
  out.push(`path:    ${loc.path === '' ? '"" (the top level)' : loc.path}`);
  // RFC 6901 pointer into the config that was sent.
  try {
    let v = JSON.parse(readFileSync(configFile, 'utf8'));
    for (const raw of loc.path.split('/').slice(1)) {
      const key = raw.replaceAll('~1', '/').replaceAll('~0', '~');
      v = v[key];
    }
    if (v !== undefined) out.push(`value:   ${JSON.stringify(v)}`);
  } catch {
    // The pointer did not resolve; the path line above is enough.
  }
} else if (loc) {
  out.push(`at:      line ${loc.line}, column ${loc.column} (offset ${loc.offset})`);
}
if (answer.suggestion) out.push(`did you mean: ${answer.suggestion}`);
process.stdout.write(`${out.join('\n')}\n`);
