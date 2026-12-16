// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { convert } from '../src/index.js';

export const here = (p) => fileURLToPath(new URL(p, import.meta.url));
export const fixture = (p) => readFileSync(here(`./fixtures/${p}`), 'utf8');

// Convert a fixture pair; file names are used as report sources.
export function convertPair(nginxPath, fpmPath, options = {}) {
  return convert({
    nginx: fixture(nginxPath),
    fpm: fpmPath ? fixture(fpmPath) : undefined,
    options: {
      nginxName: nginxPath.split('/').pop(),
      fpmName: fpmPath ? fpmPath.split('/').pop() : 'php-fpm',
      ...options,
    },
  });
}

// RFC 6901 pointer operations on a copy of a JSON value.
function walk(doc, pointer) {
  const keys = pointer.split('/').slice(1).map((k) => k.replaceAll('~1', '/').replaceAll('~0', '~'));
  const last = keys.pop();
  let parent = doc;
  for (const k of keys) parent = parent[k];
  return { parent, last };
}

export function applyPatch(doc, ops) {
  const out = structuredClone(doc);
  for (const op of ops) {
    const { parent, last } = walk(out, op.path);
    if (op.op === 'add' && Array.isArray(parent)) parent.splice(Number(last), 0, op.value);
    else if (op.op === 'add' || op.op === 'replace') parent[last] = op.value;
    else if (op.op === 'remove' && Array.isArray(parent)) parent.splice(Number(last), 1);
    else if (op.op === 'remove') delete parent[last];
    else throw new Error(`unknown op ${op.op}`);
  }
  return out;
}

// Lines of a fixture that carry a marker comment such as "# 3.7: include".
export function markedLines(text, re) {
  const out = [];
  text.split('\n').forEach((line, i) => {
    const m = re.exec(line);
    if (m) out.push({ line: i + 1, name: m[1].trim() });
  });
  return out;
}

export function lineOf(text, needle) {
  const i = text.split('\n').findIndex((l) => l.includes(needle));
  if (i === -1) throw new Error(`"${needle}" not found in fixture`);
  return i + 1;
}
