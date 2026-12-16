// SPDX-License-Identifier: Apache-2.0
//
// A small php-fpm pool file parser (INI syntax).  It reads sections
// ("[www]", "[global]"), "key = value" lines, and ";" comments.

export class FpmParseError extends Error {
  constructor(message, line) {
    super(`line ${line}: ${message}`);
    this.name = 'FpmParseError';
    this.line = line;
  }
}

// Cut a ";" comment that is outside quotes, then trim.
function stripComment(text) {
  let quote = null;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === quote) quote = null;
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === ';') {
      return text.slice(0, i).trim();
    }
  }
  return text.trim();
}

function unquote(value) {
  if (value.length >= 2) {
    const q = value[0];
    if ((q === '"' || q === "'") && value[value.length - 1] === q) {
      return value.slice(1, -1);
    }
  }
  return value;
}

// Returns {sections: [{name, line, entries: [{key, value, line}]}]}.
// Lines before the first section go into a section with name null.
export function parseFpm(text) {
  const sections = [];
  let current = { name: null, line: 0, entries: [] };
  sections.push(current);

  const lines = text.split(/\r?\n/);
  for (let idx = 0; idx < lines.length; idx++) {
    const lineNo = idx + 1;
    const raw = lines[idx].trim();
    if (raw === '' || raw.startsWith(';') || raw.startsWith('#')) continue;

    if (raw.startsWith('[')) {
      const m = /^\[([^\]]+)\]\s*(;.*)?$/.exec(raw);
      if (!m) throw new FpmParseError(`bad section header "${raw}"`, lineNo);
      current = { name: m[1].trim(), line: lineNo, entries: [] };
      sections.push(current);
      continue;
    }

    const eq = raw.indexOf('=');
    if (eq === -1) throw new FpmParseError(`line has no "=": "${raw}"`, lineNo);
    const key = raw.slice(0, eq).trim();
    const value = unquote(stripComment(raw.slice(eq + 1)));
    if (key === '') throw new FpmParseError('empty key', lineNo);
    current.entries.push({ key, value, line: lineNo });
  }

  if (sections[0].entries.length === 0) sections.shift();
  return { sections };
}
