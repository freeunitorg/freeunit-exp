// SPDX-License-Identifier: Apache-2.0
//
// A small nginx configuration parser.  It reads the file the way nginx's
// ngx_conf_read_token() does: words, quoted strings, ";", "{", "}" and
// "#" comments.  It does not follow "include": the converter reports those.

export class ParseError extends Error {
  constructor(message, line) {
    super(`line ${line}: ${message}`);
    this.name = 'ParseError';
    this.line = line;
  }
}

const SPACE = new Set([' ', '\t', '\r', '\n']);

// Remove the escapes nginx removes: \" \' \\ and \t \r \n.
// Every other backslash stays, so regexes like \.php keep their backslash.
function unescape(raw) {
  let out = '';
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (ch === '\\' && i + 1 < raw.length) {
      const next = raw[i + 1];
      if (next === '"' || next === "'" || next === '\\') { out += next; i++; continue; }
      if (next === 't') { out += '\t'; i++; continue; }
      if (next === 'r') { out += '\r'; i++; continue; }
      if (next === 'n') { out += '\n'; i++; continue; }
    }
    out += ch;
  }
  return out;
}

// Returns a list of tokens: {type: 'word'|';'|'{'|'}', value, quoted, line}.
export function tokenize(text) {
  const tokens = [];
  let i = 0;
  let line = 1;
  const n = text.length;

  while (i < n) {
    const ch = text[i];

    if (SPACE.has(ch)) {
      if (ch === '\n') line++;
      i++;
      continue;
    }

    if (ch === '#') {
      while (i < n && text[i] !== '\n') i++;
      continue;
    }

    if (ch === ';' || ch === '{' || ch === '}') {
      tokens.push({ type: ch, value: ch, quoted: false, line });
      i++;
      continue;
    }

    if (ch === '"' || ch === "'") {
      const quote = ch;
      const start = line;
      let raw = '';
      i++;
      while (true) {
        if (i >= n) throw new ParseError(`unclosed ${quote} quote`, start);
        const c = text[i];
        if (c === '\\' && i + 1 < n) {
          raw += c + text[i + 1];
          if (text[i + 1] === '\n') line++;
          i += 2;
          continue;
        }
        if (c === quote) { i++; break; }
        if (c === '\n') line++;
        raw += c;
        i++;
      }
      tokens.push({ type: 'word', value: unescape(raw), quoted: true, line: start });
      continue;
    }

    // A bare word.  It ends at a space, ";", "{" or "}".  "${" starts a
    // variable name in braces, which may hold no space.
    const start = line;
    let raw = '';
    while (i < n) {
      const c = text[i];
      if (SPACE.has(c) || c === ';' || c === '}') break;
      if (c === '{') {
        if (raw.endsWith('$')) {
          const end = text.indexOf('}', i);
          if (end === -1) throw new ParseError('unclosed "${"', start);
          raw += text.slice(i, end + 1);
          i = end + 1;
          continue;
        }
        break;
      }
      if (c === '\\' && i + 1 < n) {
        raw += c + text[i + 1];
        i += 2;
        continue;
      }
      raw += c;
      i++;
    }
    tokens.push({ type: 'word', value: unescape(raw), quoted: false, line: start });
  }

  return tokens;
}

// Returns a list of directives:
//   {name, args: [string], line, block: [directive] | undefined}
export function parseNginx(text) {
  const tokens = tokenize(text);
  let pos = 0;

  function parseList(depth, openLine) {
    const list = [];
    while (pos < tokens.length) {
      const tok = tokens[pos];
      if (tok.type === '}') {
        if (depth === 0) throw new ParseError('unexpected "}"', tok.line);
        pos++;
        return list;
      }
      if (tok.type !== 'word') {
        throw new ParseError(`unexpected "${tok.value}"`, tok.line);
      }
      const name = tok.value;
      const line = tok.line;
      const args = [];
      pos++;
      while (pos < tokens.length && tokens[pos].type === 'word') {
        args.push(tokens[pos].value);
        pos++;
      }
      if (pos >= tokens.length) {
        throw new ParseError(`"${name}" has no ";" or "{"`, line);
      }
      const end = tokens[pos];
      if (end.type === ';') {
        pos++;
        list.push({ name, args, line });
      } else if (end.type === '{') {
        pos++;
        const block = parseList(depth + 1, line);
        list.push({ name, args, line, block });
      } else {
        throw new ParseError(`unexpected "}" after "${name}"`, end.line);
      }
    }
    if (depth > 0) throw new ParseError('block has no closing "}"', openLine);
    return list;
  }

  return parseList(0, 1);
}

// The directive as text, for reports.  A block shows as "name args { ... }".
export function directiveText(d) {
  const args = d.args.map((a) => (a === '' || /[\s;{}"']/.test(a) ? JSON.stringify(a) : a));
  const text = [d.name, ...args].join(' ');
  return d.block ? `${text} { ... }` : `${text};`;
}
