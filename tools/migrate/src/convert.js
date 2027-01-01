// SPDX-License-Identifier: Apache-2.0
//
// nginx server block + one php-fpm pool -> FreeUnit JSON config.
//
// convert({nginx, fpm, options}) returns
//   {config, notConverted: [{source, line, directive, reason}],
//    notes: [{source, line, text}], errors: [{source, line, message}]}
//
// The rule: never guess silently.  Each directive is either written to the
// config, or listed in "notConverted", or explained in "notes".

import { parseNginx, directiveText, ParseError } from './nginx.js';
import { parseFpm, FpmParseError } from './fpm.js';
import { nginxReason, fpmReason } from './reasons.js';
import { nginxTimeSeconds, nginxSizeBytes, fpmTimeSeconds, intValue } from './units.js';
import { PROFILES } from './profiles.js';

export const VERSION = '0.1.0';

export const DEFAULT_OPTIONS = Object.freeze({
  appName: 'drupal',   // name of the FreeUnit application
  profile: null,       // null, or 'drupal' (src/profiles.js)
  root: null,          // replaces the nginx "root" (document root) when set
  server: 0,           // which server block to convert (0 = the first)
  pool: null,          // which php-fpm pool to convert (null = the first)
  denyStatus: 404,     // status for "deny all;": decided default 404 (nginx answers 403)
  phpIni: null,        // php.ini path for "options.file"
  phpIniScanDir: null, // value for environment.PHP_INI_SCAN_DIR
  nginxName: 'nginx',  // file names used in reports
  fpmName: 'php-fpm',
});

// CGI variables that FastCGI configs set for every request.
const CGI_PARAMS = new Set([
  'GATEWAY_INTERFACE', 'SERVER_SOFTWARE', 'QUERY_STRING', 'REQUEST_METHOD',
  'CONTENT_TYPE', 'CONTENT_LENGTH', 'SCRIPT_FILENAME', 'SCRIPT_NAME',
  'REQUEST_URI', 'DOCUMENT_URI', 'DOCUMENT_ROOT', 'SERVER_PROTOCOL',
  'REQUEST_SCHEME', 'HTTPS', 'REMOTE_ADDR', 'REMOTE_PORT', 'SERVER_ADDR',
  'SERVER_PORT', 'SERVER_NAME', 'PATH_INFO', 'PATH_TRANSLATED',
  'REDIRECT_STATUS', 'HTTP_PROXY',
]);

// PHP settings that PHP reads only at start-up (plan 3.4, howto/drupal.rst).
const PHP_STARTUP_ONLY = new Set([
  'opcache.memory_consumption', 'opcache.jit_buffer_size', 'opcache.preload',
]);
const PHP_NOT_CHECKED = new Set([
  'extension', 'zend_extension', 'disable_functions', 'disable_classes',
]);

// Settings that map to "settings.http".  Values are converted by "kind".
const HTTP_SETTINGS = {
  client_max_body_size: { member: 'max_body_size', kind: 'size' },
  client_header_timeout: { member: 'header_read_timeout', kind: 'time' },
  client_body_timeout: { member: 'body_read_timeout', kind: 'time' },
  send_timeout: { member: 'send_timeout', kind: 'time' },
  keepalive_timeout: { member: 'idle_timeout', kind: 'time' },
  client_body_buffer_size: { member: 'body_buffer_size', kind: 'size' },
  large_client_header_buffers: { kind: 'buffers' },
  client_body_temp_path: { member: 'body_temp_path', kind: 'path' },
  server_tokens: { kind: 'tokens' },
};

const NO_HEADER = new Set(['content-length', 'transfer-encoding']);

class Report {
  constructor(opt) {
    this.opt = opt;
    this.notConverted = [];
    this.notes = [];
    this.errors = [];
  }

  nc(source, line, directive, reason) {
    this.notConverted.push({ source, line, directive, reason });
  }

  ncNginx(d, reason) {
    this.nc(this.opt.nginxName, d.line, directiveText(d), reason || nginxReason(d.name, d.args));
  }

  ncFpm(e, reason) {
    this.nc(this.opt.fpmName, e.line, `${e.key} = ${e.value}`, reason || fpmReason(e.key));
  }

  note(source, line, text) {
    this.notes.push({ source, line, text });
  }

  noteNginx(d, text) {
    this.note(this.opt.nginxName, d.line, text);
  }

  noteFpm(e, text) {
    this.note(this.opt.fpmName, e.line, text);
  }
}

function escapeRegex(s) {
  return s.replace(/[\\^$.*+?()[\]{}|/]/g, (c) => (c === '/' ? '/' : `\\${c}`));
}

// A FreeUnit "uri" pattern for a literal path.  "*", "!" and "~" have a
// meaning in FreeUnit patterns, so such paths become a regex.
function literalPattern(path, prefix) {
  if (/[*]/.test(path) || path.startsWith('!') || path.startsWith('~')) {
    return `~^${escapeRegex(path)}${prefix ? '' : '$'}`;
  }
  return prefix ? `${path}*` : path;
}

// Location argument -> {kind, pattern, len} or {kind: 'named', name}.
function locationMatch(d) {
  const a = d.args;
  if (a.length === 1) {
    const p = a[0];
    if (p.startsWith('@')) return { kind: 'named', name: p };
    if (p.startsWith('=') && p.length > 1) return { kind: 'exact', path: p.slice(1) };
    if (p.startsWith('~')) return null;
    return { kind: 'prefix', path: p };
  }
  if (a.length === 2) {
    const [mod, p] = a;
    if (mod === '=') return { kind: 'exact', path: p };
    if (mod === '^~') return { kind: 'stop', path: p };
    if (mod === '~') return { kind: 'regex', pattern: `~${p}` };
    if (mod === '~*') return { kind: 'regex', pattern: p.startsWith('(?i)') ? `~${p}` : `~(?i)${p}` };
  }
  return null;
}

function withPattern(m) {
  if (m.kind === 'exact') return { ...m, pattern: literalPattern(m.path, false), len: m.path.length };
  if (m.kind === 'stop' || m.kind === 'prefix') {
    if (m.kind === 'prefix' && m.path === '/') return { ...m, kind: 'catchall', pattern: null, len: 1 };
    return { ...m, pattern: literalPattern(m.path, true), len: m.path.length };
  }
  return m;
}

function sameJson(a, b) {
  return JSON.stringify(a) === JSON.stringify(b);
}

// "expires" -> response headers, or null if not converted.
function expiresHeaders(d, r) {
  const a = d.args;
  if (a.length !== 1) return null;
  const v = a[0];
  if (v === 'off') return {};
  if (v === 'max') {
    r.noteNginx(d, 'expires max: written as the fixed "Expires" and "Cache-Control" values that nginx documents for "max" (not compared with a running nginx).');
    return { Expires: 'Thu, 31 Dec 2037 23:55:55 GMT', 'Cache-Control': 'max-age=315360000' };
  }
  if (v === 'epoch') {
    r.noteNginx(d, 'expires epoch: written as fixed "Expires" and "Cache-Control: no-cache" headers.');
    return { Expires: 'Thu, 01 Jan 1970 00:00:01 GMT', 'Cache-Control': 'no-cache' };
  }
  const neg = v.startsWith('-');
  const secs = nginxTimeSeconds(neg ? v.slice(1) : v);
  if (secs === null) return null;
  if (neg || secs === 0) {
    r.noteNginx(d, `${directiveText(d)} written as "Cache-Control: no-cache" only. nginx also sends an "Expires" date in the past; FreeUnit cannot compute a date per response.`);
    return { 'Cache-Control': 'no-cache' };
  }
  r.noteNginx(d, `${directiveText(d)} written as "Cache-Control: max-age=${secs}" only. nginx also sends an "Expires" date; FreeUnit cannot compute a date per response.`);
  return { 'Cache-Control': `max-age=${secs}` };
}

// "add_header" -> [name, value] or null.
function addHeader(d) {
  const a = d.args.filter((x) => x !== 'always');
  if (a.length !== 2) return null;
  const [name, value] = a;
  if (value.includes('$') || NO_HEADER.has(name.toLowerCase())) return null;
  return [name, value];
}

export function convert({ nginx, fpm, options } = {}) {
  const opt = { ...DEFAULT_OPTIONS, ...(options || {}) };
  for (const k of Object.keys(opt)) if (opt[k] === undefined) opt[k] = DEFAULT_OPTIONS[k];
  const r = new Report(opt);
  const N = opt.nginxName;
  const F = opt.fpmName;
  const app = opt.appName;

  const result = () => ({
    config: r.errors.length ? null : config,
    notConverted: sortByLine(r.notConverted, [N, F]),
    notes: sortByLine(r.notes, [N, F]),
    errors: r.errors,
  });
  let config = {};

  if (opt.profile !== null && !Object.hasOwn(PROFILES, opt.profile)) {
    r.errors.push({ source: null, line: 0, message: `There is no profile "${opt.profile}". Known profiles: ${Object.keys(PROFILES).join(', ')}.` });
    return result();
  }
  const profile = opt.profile === null ? null : PROFILES[opt.profile];

  if (typeof nginx !== 'string' || nginx.trim() === '') {
    r.errors.push({ source: N, line: 0, message: 'The nginx input is empty.' });
    return result();
  }

  // ---- Parse --------------------------------------------------------------

  let tree;
  try {
    tree = parseNginx(nginx);
  } catch (e) {
    if (!(e instanceof ParseError)) throw e;
    r.errors.push({ source: N, line: e.line, message: e.message });
    return result();
  }

  let pool = null;
  let fpmSections = [];
  if (typeof fpm === 'string' && fpm.trim() !== '') {
    try {
      fpmSections = parseFpm(fpm).sections;
    } catch (e) {
      if (!(e instanceof FpmParseError)) throw e;
      r.errors.push({ source: F, line: e.line, message: e.message });
      return result();
    }
  }

  // ---- Find the server block ----------------------------------------------

  const servers = [];
  const walkTop = (list, level) => {
    for (const d of list) {
      if (d.name === 'server' && d.block && level !== 'server') {
        servers.push(d);
      } else if (d.name === 'http' && d.block && level === 'main') {
        walkTop(d.block, 'http');
      } else if (level === 'http') {
        r.ncNginx(d, `${nginxReason(d.name, d.args) === nginxReason('-') ? 'http-level directive: v0 reads only the server block. Move it into the server block if it applies there, or convert it by hand.' : `http-level directive: v0 reads only the server block. ${nginxReason(d.name, d.args)}`}`);
      } else {
        r.ncNginx(d, d.name === 'worker_processes' || d.name === 'error_log' || d.name === 'events' || d.name === 'user' || d.name === 'pid'
          ? nginxReason(d.name, d.args)
          : `Outside the server block: v0 reads only the server block. ${nginxReason(d.name, d.args)}`);
      }
    }
  };
  walkTop(tree, 'main');

  if (servers.length === 0) {
    r.errors.push({ source: N, line: 0, message: 'No "server { ... }" block found.' });
    return result();
  }
  const idx = Number(opt.server) || 0;
  if (idx < 0 || idx >= servers.length) {
    r.errors.push({ source: N, line: 0, message: `There is no server block number ${idx} (found ${servers.length}).` });
    return result();
  }
  const server = servers[idx];
  servers.forEach((s, i) => { if (i !== idx) r.ncNginx(s); });

  // ---- Pick the pool ------------------------------------------------------

  for (const s of fpmSections) {
    if (s.name === null || s.name === 'global') continue;
    if (pool === null && (opt.pool === null || opt.pool === s.name)) pool = s;
  }
  if (opt.pool !== null && pool === null && fpmSections.length) {
    r.errors.push({ source: F, line: 0, message: `There is no pool named "${opt.pool}".` });
    return result();
  }
  for (const s of fpmSections) {
    if (s === pool) continue;
    if (s.name === null || s.name === 'global') {
      for (const e of s.entries) {
        const reason = fpmReason(e.key);
        r.ncFpm(e, s.name === 'global' && reason === fpmReason('-') ? 'php-fpm [global] option: no FreeUnit config option.' : reason);
      }
    } else {
      r.nc(F, s.line, `[${s.name}]`, 'v0 converts one pool (see the "pool" option). Convert this pool by hand or run the converter again for it.');
    }
  }

  // ---- State collected from the server block -------------------------------

  const st = {
    listeners: {},
    listenSeen: false,
    root: null,
    rootLine: 0,
    http: {},
    httpLines: {},
    serverHeaders: {},
    serverHeadersSeen: false,
    accessLog: undefined,
    forwarded: { source: [], header: null, recursive: null, lines: [] },
    locations: [],
    named: new Map(),
    timeouts: [],      // {seconds, text, source, line}
    environment: {},
    directIndex: null,
    phpLocations: 0,
    scripts: new Map(), // script -> target name
    replacedPhp: [],    // PHP locations that a profile replaces
  };

  // FastCGI directives, in the server block or in a PHP location.
  function fastcgi(d) {
    switch (d.name) {
      case 'fastcgi_pass':
        r.noteNginx(d, `${directiveText(d)} FreeUnit runs PHP itself: requests go to "applications/${app}"; the php-fpm pool settings go to that application.`);
        return true;
      case 'fastcgi_index':
        if (d.args[0] === 'index.php') {
          r.noteNginx(d, 'fastcgi_index index.php: nothing to write; the PHP index file of FreeUnit is index.php by default.');
        } else {
          st.directIndex = d.args[0];
          r.noteNginx(d, `fastcgi_index ${d.args[0]}: written as "index" of the "direct" target.`);
        }
        return true;
      case 'fastcgi_split_path_info':
        r.noteNginx(d, 'fastcgi_split_path_info: no option needed. The "direct" target finds the script in a URI like /index.php/path and passes the rest as PATH_INFO (tested), if the route sends such URIs to it.');
        return true;
      case 'fastcgi_read_timeout': {
        const s = nginxTimeSeconds(d.args[0] || '');
        if (s === null) { r.ncNginx(d, 'The value is not whole seconds.'); return true; }
        st.timeouts.push({ seconds: s, text: directiveText(d), source: N, line: d.line });
        return true;
      }
      case 'fastcgi_param': {
        const [name, value = '', flag] = d.args;
        if (CGI_PARAMS.has(name)) {
          const extra = name === 'HTTPS'
            ? ' For HTTPS behind a proxy, set "forwarded" with "protocol" on the listener by hand.'
            : '';
          r.ncNginx(d, `Standard CGI variable. FreeUnit's PHP module sets $_SERVER values itself; it was not checked that it sets this one with the same value.${extra}`);
          return true;
        }
        if (value.includes('$') || flag !== undefined) {
          r.ncNginx(d, 'fastcgi_param with nginx variables has no FreeUnit equal.');
          return true;
        }
        st.environment[name] = value;
        r.ncNginx(d, `Partly converted: written to applications.${app}.environment, so PHP sees it with getenv() and $_ENV. It is not in $_SERVER: FreeUnit's PHP module fills $_SERVER from the request only (tested with PHP 8.3). Code that reads $_SERVER['${name}'] must change.`);
        return true;
      }
      default:
        return false;
    }
  }

  // Server-level directives.
  for (const d of server.block) {
    if (d.name === 'location') { st.locations.push(d); continue; }
    if (d.name.startsWith('fastcgi_') && fastcgi(d)) continue;
    if (Object.hasOwn(HTTP_SETTINGS, d.name)) { httpSetting(d); continue; }

    switch (d.name) {
      case 'listen': listen(d); break;
      case 'server_name':
        r.noteNginx(d, `${directiveText(d)} not written. With one server block, nginx uses it for every request on its listen address, so no "host" match is needed.`);
        break;
      case 'root':
        if (d.args.length !== 1 || d.args[0].includes('$')) { r.ncNginx(d, 'root with variables is not converted.'); break; }
        st.root = d.args[0];
        st.rootLine = d.line;
        break;
      case 'index':
        indexDirective(d);
        break;
      case 'access_log': accessLog(d); break;
      case 'add_header': {
        const h = addHeader(d);
        if (!h) { r.ncNginx(d, 'add_header with variables, or with a header FreeUnit refuses (Content-Length, Transfer-Encoding), is not converted.'); break; }
        st.serverHeaders[h[0]] = h[1];
        st.serverHeadersSeen = true;
        r.noteNginx(d, `${directiveText(d)} written to "response_headers" of each route step that has no add_header of its own (the nginx inheritance rule). nginx sends it only for some status codes unless "always" is set; FreeUnit was not checked for this.`);
        break;
      }
      case 'gzip':
        if (d.args[0] === 'off') r.noteNginx(d, 'gzip off: nothing to write; compression is off by default in FreeUnit.');
        else r.ncNginx(d);
        break;
      case 'set_real_ip_from':
        st.forwarded.source.push(...d.args);
        st.forwarded.lines.push(d);
        break;
      case 'real_ip_header':
        st.forwarded.header = d.args[0];
        st.forwarded.lines.push(d);
        break;
      case 'real_ip_recursive':
        st.forwarded.recursive = d.args[0] === 'on';
        st.forwarded.lines.push(d);
        break;
      case 'error_log':
        r.ncNginx(d);
        break;
      default:
        r.ncNginx(d);
    }
  }

  function listen(d) {
    st.listenSeen = true;
    const [addr, ...params] = d.args;
    if (!addr || addr.startsWith('unix:')) { r.ncNginx(d, 'FreeUnit listeners are IP sockets; a unix socket listener is not converted.'); return; }
    if (params.includes('ssl') || params.includes('quic')) {
      r.ncNginx(d, params.includes('quic') ? nginxReason('http3') : nginxReason('ssl'));
      return;
    }
    let key;
    if (/^\d+$/.test(addr)) key = `*:${addr}`;
    else if (/^(\*|\d{1,3}(\.\d{1,3}){3}|\[[0-9a-fA-F:.]+\]):\d+$/.test(addr)) key = addr;
    else if (/^(\d{1,3}(\.\d{1,3}){3}|\*)$/.test(addr)) key = `${addr}:80`;
    else { r.ncNginx(d, 'This listen address is not converted (host names are not).'); return; }

    const listener = { pass: 'routes' };
    for (const p of params) {
      if (p === 'default_server' || p === 'default') {
        r.noteNginx(d, `${p}: nothing to write; with one server block it serves every request on ${key}.`);
      } else if (p.startsWith('backlog=')) {
        const n = intValue(p.slice(8));
        if (n === null) r.nc(N, d.line, directiveText(d), `"${p}" is not a number.`);
        else listener.backlog = n;
      } else if (p === 'http2') {
        r.nc(N, d.line, directiveText(d), `The listener is converted without "${p}". ${nginxReason('http2')}`);
      } else {
        r.nc(N, d.line, directiveText(d), `The listener is converted without "${p}": no FreeUnit option.`);
      }
    }
    if (st.listeners[key]) r.noteNginx(d, `${key} is listed twice; written once.`);
    st.listeners[key] = listener;
  }

  function httpSetting(d, inLocation) {
    if (inLocation) {
      r.ncNginx(d, 'FreeUnit sets this in "settings.http", which is global. A value per location is not converted.');
      return;
    }
    const spec = HTTP_SETTINGS[d.name];
    const v = d.args[0] || '';
    const set = (member, value) => { st.http[member] = value; st.httpLines[member] = d.line; };
    switch (spec.kind) {
      case 'size': {
        const b = nginxSizeBytes(v);
        if (b === null) { r.ncNginx(d, 'The size is not understood.'); return; }
        if (b === 0 && d.name === 'client_max_body_size') {
          r.ncNginx(d, 'client_max_body_size 0 turns the limit off in nginx. The meaning of 0 in FreeUnit "max_body_size" was not checked. Set a large value by hand.');
          return;
        }
        if (d.args.length !== 1) { r.ncNginx(d, 'Extra arguments are not converted.'); return; }
        set(spec.member, b);
        return;
      }
      case 'time': {
        const s = nginxTimeSeconds(v);
        if (s === null) { r.ncNginx(d, 'The value is not whole seconds.'); return; }
        if (d.name === 'keepalive_timeout' && s === 0) {
          r.ncNginx(d, 'keepalive_timeout 0 turns keep-alive off in nginx. FreeUnit has no option for that.');
          return;
        }
        set(spec.member, s);
        if (d.args.length > 1) {
          r.nc(N, d.line, directiveText(d), `Only the first value is converted (to "${spec.member}"). The second value sets a response header in nginx and has no FreeUnit equal.`);
        }
        return;
      }
      case 'buffers': {
        const n = intValue(d.args[0] || '');
        const size = nginxSizeBytes(d.args[1] || '');
        if (n === null || size === null) { r.ncNginx(d, 'The values are not understood.'); return; }
        set('large_header_buffers', n);
        set('large_header_buffer_size', size);
        return;
      }
      case 'path':
        if (d.args.length !== 1) { r.ncNginx(d, 'Only a path without "levels" is converted.'); return; }
        set(spec.member, v);
        return;
      case 'tokens':
        if (v === 'off') set('server_version', false);
        else if (v === 'on') r.noteNginx(d, 'server_tokens on: nothing to write; FreeUnit sends its version by default.');
        else r.ncNginx(d, `server_tokens ${v} is not converted.`);
        return;
      default:
        r.ncNginx(d);
    }
  }

  function indexDirective(d) {
    r.ncNginx(d, 'Not converted: nginx tries this list for directory URIs. FreeUnit\'s "share" uses its own "index" option (default index.html) and the PHP "direct" target uses "index" (default index.php); a directory request that reaches the share runs the fallback script, not the index.php of that directory. Check directory URLs by hand.');
  }

  function accessLog(d, inLocation) {
    if (d.args[0] === 'off') {
      if (inLocation) r.ncNginx(d, 'Per-location "access_log off" is not converted. FreeUnit has one access log; its "if" option can skip requests (not checked).');
      else r.noteNginx(d, 'access_log off: nothing to write; FreeUnit writes no access log by default.');
      return;
    }
    if (inLocation) { r.ncNginx(d, 'FreeUnit has one global access log; a log per location is not converted.'); return; }
    if (st.accessLog !== undefined) { r.ncNginx(d, 'FreeUnit has one access log; only the first one is converted.'); return; }
    const [path, format, ...rest] = d.args;
    if (path.startsWith('syslog:') || path.includes('$')) { r.ncNginx(d, 'Only a file path is converted.'); return; }
    if (format && format !== 'combined') {
      r.ncNginx(d, `The path is not written: the log format "${format}" is not converted. ${nginxReason('log_format')}`);
      return;
    }
    if (rest.length) { r.nc(N, d.line, directiveText(d), `The log is converted without "${rest.join(' ')}": no FreeUnit option.`); }
    st.accessLog = path;
    r.noteNginx(d, `${directiveText(d)} written as "access_log": "${path}". FreeUnit uses its own default format, which was not compared with the nginx "combined" format.`);
  }

  // ---- Root ---------------------------------------------------------------

  let root = st.root;
  if (opt.root) {
    root = opt.root;
    r.note(N, st.rootLine || null, st.root ? `root ${st.root} replaced by the "root" option: ${opt.root}.` : `Document root taken from the "root" option: ${opt.root}.`);
  }
  if (!root) {
    root = '/path/to/docroot';
    r.nc(N, server.line, 'server { ... }', 'The server block has no "root". The config uses "/path/to/docroot"; replace it, or pass the "root" option.');
  }
  root = root.replace(/\/+$/, '') || '/';
  const share = (base) => `${base === '/' ? '' : base}$uri`;
  const phpRoot = `${root === '/' ? '' : root}/`;

  // ---- Locations ----------------------------------------------------------

  for (const loc of st.locations) {
    const m = locationMatch(loc);
    if (m && m.kind === 'named') st.named.set(m.name, { loc, used: false });
  }
  const nginxHasPhp = st.locations.some((l) => l.block.some((d) => d.name === 'fastcgi_pass'));
  // The profile always adds a PHP step, so a front controller works too.
  const hasPhp = nginxHasPhp || profile !== null;

  // A named location that only does "rewrite ^ /index.php;" is a front
  // controller.  Returns the script name or null.
  function namedFrontController(name) {
    const entry = st.named.get(name);
    if (!entry) return null;
    if (entry.used) return entry.script;
    const body = entry.loc.block;
    if (body.length !== 1 || body[0].name !== 'rewrite') return null;
    const [re, target, flag] = body[0].args;
    if (!['^', '^(.*)$', '^/(.*)$', '.*', '^.*$'].includes(re)) return null;
    if (flag !== undefined && flag !== 'last' && flag !== 'break') return null;
    const script = frontScript(target, entry.loc.block[0]);
    if (!script) return null;
    entry.used = true;
    entry.script = script;
    return script;
  }

  // "/index.php?$query_string" -> "index.php", or null.
  function frontScript(uri, d) {
    const mm = /^\/([A-Za-z0-9_.-]+\.php)(\?(.*))?$/.exec(uri);
    if (!mm) return null;
    const q = mm[3];
    if (q !== undefined && q !== '$query_string' && q !== '$args' && q !== '') return null;
    if (q === undefined && d) {
      r.noteNginx(d, `${directiveText(d)}: FreeUnit's fallback passes the request with its query string (tested). Check that nginx kept the query string for this form too (not checked).`);
    }
    return mm[1];
  }

  function targetFor(script) {
    if (!st.scripts.has(script)) {
      const base = script === 'index.php' ? 'index' : script.replace(/\.php$/, '').replace(/[^A-Za-z0-9_-]/g, '_');
      st.scripts.set(script, base);
    }
    return st.scripts.get(script);
  }

  // try_files -> {fallback: action | null} or null when not converted.
  function tryFiles(d) {
    const args = d.args;
    if (args.length < 2 || args[0] !== '$uri') { r.ncNginx(d); return null; }
    const last = args[args.length - 1];
    for (const f of args.slice(1, -1)) {
      if (f === '$uri/') {
        r.nc(N, d.line, directiveText(d), 'The "$uri/" part (directory index) is not converted exactly: FreeUnit\'s share serves its own "index" file (default index.html) for a directory, and nginx uses its "index" list. The rest of this try_files is converted.');
      } else {
        r.ncNginx(d, `The file "${f}" in try_files is not converted.`);
        return null;
      }
    }
    if (/^=\d+$/.test(last)) {
      if (last === '=404') return { fallback: null };
      r.ncNginx(d, `try_files with "${last}" is not converted; a share without fallback answers 404.`);
      return null;
    }
    let script = null;
    if (last.startsWith('@')) {
      script = namedFrontController(last);
      if (!script) {
        r.ncNginx(d, `The named location ${last} is not a plain front controller ("rewrite ^ /index.php;"), so this try_files is not converted.`);
        return null;
      }
    } else {
      script = frontScript(last, d);
      if (!script) {
        r.ncNginx(d, 'Only a fallback to a front controller like /index.php?$query_string is converted. Query strings with other values (such as q=$uri) are not.');
        return null;
      }
    }
    if (!hasPhp) {
      r.ncNginx(d, 'The fallback goes to a PHP script, but no location passes PHP to FastCGI. The share is written without fallback.');
      return { fallback: null };
    }
    return { fallback: { pass: `applications/${app}/${targetFor(script)}` } };
  }

  const steps = [];
  let fileOrder = 0;

  for (const loc of st.locations) {
    const m0 = locationMatch(loc);
    if (!m0) { r.ncNginx(loc, 'This location form is not converted.'); continue; }
    if (m0.kind === 'named') continue;
    const m = withPattern(m0);
    if (m.kind === 'exact' && /%/.test(m.path)) { r.ncNginx(loc, 'Locations with "%" are not converted.'); continue; }

    let denyAll = false;
    let ret = null;
    const php = loc.block.some((d) => d.name === 'fastcgi_pass');
    let tf = null;
    let tfSeen = false;
    let headers = null;
    let ownHeaders = false;
    let locRoot = null;
    let skip = false;

    for (const d of loc.block) {
      if (d.name.startsWith('fastcgi_') && fastcgi(d)) continue;
      if (Object.hasOwn(HTTP_SETTINGS, d.name)) { httpSetting(d, true); continue; }
      switch (d.name) {
        case 'location':
          r.ncNginx(d, 'Nested locations are not converted.');
          break;
        case 'deny':
          if (d.args[0] === 'all') denyAll = true;
          else r.ncNginx(d, 'Address rules are not converted. FreeUnit has "match": {"source": ...}; write the step by hand.');
          break;
        case 'allow':
          if (d.args[0] === 'all') r.noteNginx(d, 'allow all: nothing to write.');
          else if (loc.block.some((x) => x.name === 'deny' && x.args[0] === 'all')) r.ncNginx(d, 'Address rules are not converted. The location is written as denied for every client. To allow these addresses, add a step with "match": {"uri": ..., "source": ...} before the deny list by hand.');
          else r.ncNginx(d, 'Address rules are not converted. FreeUnit has "match": {"source": ...}; write the step by hand.');
          break;
        case 'return': {
          const code = intValue(d.args[0] || '');
          if (code === null || d.args.length > 2) { r.ncNginx(d); skip = true; break; }
          const text = d.args[1];
          if (text !== undefined && !(code >= 300 && code < 400)) {
            r.ncNginx(d, 'return with a response body is not converted: FreeUnit "return" sends no body.');
            skip = true;
            break;
          }
          if (text !== undefined && text.includes('$')) {
            r.ncNginx(d, 'return with nginx variables in the URL is not converted.');
            skip = true;
            break;
          }
          ret = { code, location: text };
          break;
        }
        case 'try_files':
          tfSeen = true;
          if (php) { r.noteNginx(d, `${directiveText(d)}: nothing to write; the "direct" target answers 404 when the script file does not exist (tested).`); break; }
          tf = tryFiles(d);
          if (!tf) skip = true;
          break;
        case 'expires': {
          const h = expiresHeaders(d, r);
          if (!h) { r.ncNginx(d, 'This expires form is not converted.'); break; }
          headers = { ...(headers || {}), ...h };
          break;
        }
        case 'add_header': {
          const h = addHeader(d);
          if (!h) { r.ncNginx(d, 'add_header with variables, or with a header FreeUnit refuses (Content-Length, Transfer-Encoding), is not converted.'); break; }
          headers = { ...(headers || {}), [h[0]]: h[1] };
          ownHeaders = true;
          break;
        }
        case 'root':
          if (d.args.length !== 1 || d.args[0].includes('$')) { r.ncNginx(d); skip = true; break; }
          locRoot = d.args[0].replace(/\/+$/, '') || '/';
          if (opt.root) r.noteNginx(d, `${directiveText(d)} kept for this location; the "root" option replaces only the server root.`);
          break;
        case 'index':
          indexDirective(d);
          break;
        case 'access_log':
          accessLog(d, true);
          break;
        case 'alias':
        case 'proxy_pass':
        case 'internal':
          r.ncNginx(d);
          skip = true;
          break;
        default:
          r.ncNginx(d);
      }
    }

    if (skip) {
      r.ncNginx(loc, 'The location is not converted because of the directives listed for it. Requests that match it go to the next route steps.');
      continue;
    }

    // Inherit server add_header when the location has none of its own.
    if (!ownHeaders && st.serverHeadersSeen) headers = { ...st.serverHeaders, ...(headers || {}) };

    let action;
    let deny = false;
    if (denyAll) {
      action = { return: Number(opt.denyStatus) };
      deny = true;
    } else if (ret) {
      action = { return: ret.code };
      if (ret.location !== undefined) action.location = ret.location;
      if (ret.code >= 400) deny = true;
    } else if (php) {
      if (locRoot && locRoot !== root) {
        r.ncNginx(loc, 'A PHP location with its own root is not converted.');
        continue;
      }
      st.phpLocations++;
      action = { pass: `applications/${app}/direct` };
      if (profile) {
        if (headers && Object.keys(headers).length) action.response_headers = headers;
        st.replacedPhp.push({ line: loc.line, pattern: m.pattern, text: directiveText(loc), action });
        continue;
      }
    } else {
      action = { share: share(locRoot || root) };
      if (tf && tf.fallback) action.fallback = tf.fallback;
      if (!tfSeen) {
        r.noteNginx(loc, `${directiveText(loc)} has no try_files or handler: written as a "share" without fallback (nginx serves the file or answers 404).`);
      }
    }
    if (headers && !deny && Object.keys(headers).length) action.response_headers = headers;

    steps.push({ kind: m.kind, pattern: m.pattern, len: m.len || 0, order: fileOrder++, line: loc.line, action, deny });
  }

  // Unused or not understood named locations.
  for (const [name, entry] of st.named) {
    if (entry.used) {
      r.noteNginx(entry.loc, `${name} (${directiveText(entry.loc.block[0])}) written as the "fallback" of the share to target "${targetFor(entry.script)}" (script ${entry.script}).`);
    } else {
      r.ncNginx(entry.loc, `The named location ${name} is not converted: only a plain front controller used by try_files is.`);
    }
  }

  // ---- Route order --------------------------------------------------------

  const hasCatchall = steps.some((s) => s.kind === 'catchall' && !s.deny);
  if (!hasCatchall) {
    steps.push({ kind: 'catchall', pattern: null, len: 0, order: fileOrder++, line: null, action: { share: share(root), ...(st.serverHeadersSeen ? { response_headers: { ...st.serverHeaders } } : {}) }, deny: false, synthetic: true });
    const skipped = st.locations.some((l) => l.args.length === 1 && l.args[0] === '/' && !st.replacedPhp.some((p) => p.line === l.line));
    r.note(N, server.line, `${skipped ? '"location /" is not converted' : 'No "location /"'}: a last step serves files from the root without fallback, as nginx does for URIs that no location matches.`);
  }

  const rank = { exact: 1, stop: 2, regex: 3, prefix: 4, catchall: 5 };
  const denies = steps.filter((s) => s.deny);
  const others = steps.filter((s) => !s.deny).sort((a, b) => {
    if (rank[a.kind] !== rank[b.kind]) return rank[a.kind] - rank[b.kind];
    if (a.kind === 'stop' || a.kind === 'prefix') return b.len - a.len || a.order - b.order;
    return a.order - b.order;
  });

  // A "^~" prefix wins in nginx only when it is the longest matching prefix.
  for (const p of others.filter((s) => s.kind === 'prefix')) {
    for (const s of others.filter((x) => x.kind === 'stop')) {
      const sp = s.pattern.replace(/\*$/, '');
      const pp = p.pattern.replace(/\*$/, '');
      if (pp.startsWith(sp) && pp.length > sp.length) {
        r.note(N, p.line, `The prefix location ${pp} is longer than the "^~" location ${sp}. nginx then checks regex locations first for its URIs; the route order here puts ${sp} first. Check this by hand.`);
      }
    }
  }

  // Profile: front controller on the catch-all step.
  if (profile) profileFallback(others.find((s) => s.kind === 'catchall'));

  // Deny steps first, grouped by status (plan 3.2 "Deny list first").
  const routes = [];
  const explain = [];
  const groups = new Map();
  const profileDeny = profile ? new Set(profile.deny) : new Set();
  const keptDeny = [];
  // A pattern in both lists: with the same status (404) it is written once,
  // in the profile step.  With another status the nginx step keeps it, and
  // the profile step leaves it out, so the nginx status is not lost.
  const nginxOwn = new Set(denies
    .filter((s) => profileDeny.has(s.pattern || '*') && !sameJson(s.action, { return: 404 }))
    .map((s) => s.pattern || '*'));
  if (profile) {
    routes.push({ match: { uri: profile.deny.filter((x) => !nginxOwn.has(x)) }, action: { return: 404 } });
    explain.push({ what: 'profile deny', lines: [null] });
  }
  for (const s of denies) {
    const pattern = s.pattern || '*';
    if (profileDeny.has(pattern) && !nginxOwn.has(pattern)) {
      r.note(N, s.line, `${pattern}: this pattern is also in the deny list of profile ${profile.name}, with the same status 404. It is written once, in the first step.`);
      continue;
    }
    if (nginxOwn.has(pattern)) {
      r.note(N, s.line, `${pattern}: this pattern is also in the deny list of profile ${profile.name}, but nginx answers ${JSON.stringify(s.action)}. The profile step leaves it out, and the nginx step keeps its status.`);
    }
    keptDeny.push(pattern);
    const key = JSON.stringify(s.action);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push({ ...s, pattern });
  }
  for (const g of groups.values()) {
    const patterns = g.map((s) => s.pattern);
    routes.push({ match: { uri: patterns.length === 1 ? patterns[0] : patterns }, action: g[0].action });
    explain.push({ what: 'deny list', lines: g.map((s) => s.line) });
  }
  if (profile) profileSteps();
  for (const s of others) {
    const prev = routes[routes.length - 1];
    const prevInfo = explain[explain.length - 1];
    if (s.pattern && prev && prev.match && prevInfo.what === s.kind && sameJson(prev.action, s.action) && prevInfo.mergeable) {
      prev.match.uri = [].concat(prev.match.uri, s.pattern);
      prevInfo.lines.push(s.line);
      continue;
    }
    routes.push(s.pattern ? { match: { uri: s.pattern }, action: s.action } : { action: s.action });
    explain.push({ what: s.kind, lines: [s.line], mergeable: !!s.pattern });
  }

  // The PHP steps of the profile: the entry points, then every other .php.
  function profileSteps() {
    const pn = profile.name;
    const direct = { pass: `applications/${app}/direct` };
    let action = direct;
    const rp = st.replacedPhp;
    if (rp.length && rp.every((p) => sameJson(p.action, rp[0].action))) {
      action = rp[0].action;
    } else if (rp.length) {
      r.note(null, null, `Profile ${pn}: the PHP locations have different response headers. The PHP entry points step is written without "response_headers"; add them by hand.`);
    } else if (st.serverHeadersSeen) {
      action = { ...direct, response_headers: { ...st.serverHeaders } };
    }
    routes.push({ match: { uri: [...profile.entryPoints] }, action });
    explain.push({ what: 'profile php', lines: rp.length ? rp.map((p) => p.line) : [null] });
    routes.push({ match: { uri: [...profile.phpDeny] }, action: { return: 404 } });
    explain.push({ what: 'profile php deny', lines: [null] });

    r.note(null, null, `Profile ${pn}: the PHP route uses the PHP entry points of ${profile.source}: ${profile.entryPoints.join(', ')}. This list was used, not the nginx PHP location. The drupal.json of the DDEV add-on leaves out ${profile.notInDdev.join(', ')}; this list has them.`);
    for (const p of rp) {
      r.note(N, p.line, `${p.text}: profile ${pn} replaces this PHP location with the PHP entry points step. Its pattern is not written. A .php URI that it matched and that is not in the list now answers 404.`);
    }
    if (!rp.length) {
      st.phpLocations = 1;
      r.note(null, null, `Profile ${pn}: no location passes PHP to FastCGI. The profile adds the PHP entry points step and the "direct" target.`);
    }
    r.note(null, null, `Profile ${pn} adds the step ${JSON.stringify(profile.phpDeny)} with "return": 404 after the entry points, as the recipe does: every other .php URI answers 404. These are globs and match case-sensitively: "*.php" does not match ".PHP".`);
    r.note(null, null, `Profile ${pn} puts its PHP steps right after the deny list, before the steps from the nginx locations, as the recipe does, so no .php URI reaches a "share". In nginx an exact or "^~" location can take a .php URI first; check such locations by hand.`);

    const ci = keptDeny.filter((x) => x.startsWith('~(?i)'));
    const caseText = ci.length
      ? `The deny patterns kept from nginx that ignore case (${ci.length} "~(?i)" regexes) still cover case variants of what they match.`
      : 'No deny pattern kept from nginx ignores case, so case variants such as /core/composer.JSON are not denied.';
    r.note(null, null, `Profile ${pn} adds the deny list of ${profile.source} as the first step ("return": 404, ${profile.deny.length} patterns). As the recipe says, its patterns match case-sensitively: "*.yml" does not deny ".YML", and "*/Root" does not deny "*/ROOT". ${caseText}`);
    if (groups.size) {
      r.note(null, null, `Profile ${pn}: the deny steps from nginx follow the deny list of the profile as their own steps. One shared step would also apply the "!*/.well-known/*" exception of the recipe to the nginx patterns.`);
    }
    if (Number(opt.denyStatus) !== 404) {
      r.note(null, null, `Profile ${pn}: the steps of the profile answer 404, as the recipe does. The "denyStatus" option changes the steps from "deny all;"; a recipe pattern that nginx denies with another status keeps the nginx status.`);
    }
  }

  // A front controller on the catch-all step: keep the one from nginx, or
  // add the one of the recipe when nginx has none.
  function profileFallback(ca) {
    const pn = profile.name;
    if (!ca || ca.action.share === undefined) {
      r.note(null, null, `Profile ${pn}: the last step is not a "share", so the profile adds no fallback to index.php.`);
      return;
    }
    if (ca.action.fallback) {
      r.note(null, null, `Profile ${pn}: the "share" and its fallback ${JSON.stringify(ca.action.fallback)} are kept as converted from nginx.`);
      return;
    }
    if (st.scripts.size) {
      r.note(null, null, `Profile ${pn}: the last "share" has no fallback. nginx has a front controller only in other locations, so the profile adds none here; check it by hand.`);
      return;
    }
    const { share: sh, ...rest } = ca.action;
    ca.action = { share: sh, fallback: { pass: `applications/${app}/${targetFor('index.php')}` }, ...rest };
    r.note(N, ca.line, `Profile ${pn}: nginx has no front controller. The profile adds "fallback": ${JSON.stringify(ca.action.fallback)} to the last "share", as the recipe does: a URI that is not a file runs index.php.`);
  }

  const what = {
    'deny list': 'deny list', exact: '"=" exact', stop: '"^~" prefix', regex: 'regex', prefix: 'prefix', catchall: 'catch-all',
    'profile deny': 'deny list of the profile', 'profile php': 'PHP entry points of the profile', 'profile php deny': 'other .php of the profile',
  };
  r.note(null, null, `Route order chosen (FreeUnit takes the first step that matches): ${explain.map((e, i) => `${i}: ${what[e.what]} (${e.lines.map((l) => (l === null ? 'added' : `line ${l}`)).join(', ')})`).join('; ')}.`);
  if (st.locations.some((l) => l.block.some((d) => d.name === 'deny' && d.args[0] === 'all'))) {
    r.note(null, null, Number(opt.denyStatus) === 404
      ? '"deny all;" is written as "return": 404. This is the decided default of the converter, as in the Drupal recipe; nginx answers 403. Set the "denyStatus" option (--deny-status 403) to answer 403.'
      : `"deny all;" is written as "return": ${opt.denyStatus} (the "denyStatus" option). The decided default is 404, as in the Drupal recipe; nginx answers 403.`);
  }
  if ((denies.length || profile) && others.some((s) => s.kind !== 'regex' && s.kind !== 'catchall')) {
    r.note(null, null, 'The deny list comes first. In nginx an exact or "^~" location can win over a regex deny location; here the deny list wins for every URI. Check that no URI that nginx allowed is now denied.');
  }

  // ---- Listeners ----------------------------------------------------------

  if (!st.listenSeen) {
    r.nc(N, server.line, 'server { ... }', 'The server block has no "listen". No listener is written; add one, for example "*:80": {"pass": "routes"}.');
  }
  const fw = st.forwarded;
  if (fw.lines.length) {
    if (fw.source.length && fw.header && fw.header !== 'proxy_protocol') {
      const forwarded = { client_ip: fw.header, source: fw.source };
      if (fw.recursive !== null) forwarded.recursive = fw.recursive;
      for (const l of Object.values(st.listeners)) l.forwarded = forwarded;
      for (const d of fw.lines) r.noteNginx(d, `${directiveText(d)} written to "forwarded" on each listener.`);
    } else {
      for (const d of fw.lines) r.ncNginx(d, 'Real IP settings are converted only when set_real_ip_from and real_ip_header (a header name) are both set.');
    }
  }

  // ---- Pool ---------------------------------------------------------------

  const appCfg = { type: 'php' };
  const limits = {};
  const phpOptions = { admin: {}, user: {} };
  let workingDirectory = null;

  if (pool) {
    const pm = {};
    const sub = (v) => v.replaceAll('$pool', pool.name);
    for (const e0 of pool.entries) {
      const e = { ...e0, value: sub(e0.value) };
      const k = e.key;
      let m;
      if ((m = /^(php_value|php_flag|php_admin_value|php_admin_flag)\[(.+)\]$/.exec(k))) {
        const [, kind, name] = m;
        const level = kind.startsWith('php_admin') ? 'admin' : 'user';
        if (PHP_STARTUP_ONLY.has(name)) {
          r.ncFpm(e, 'PHP reads this setting only at start-up; FreeUnit applies "admin" and "user" options later. Put it in the php.ini that "options.file" names.');
          continue;
        }
        if (PHP_NOT_CHECKED.has(name)) {
          r.ncFpm(e, 'php-fpm treats this setting in a special way; how FreeUnit applies it was not checked. Put it in php.ini.');
          continue;
        }
        let value = e.value;
        if (kind.endsWith('_flag')) {
          const f = value.toLowerCase();
          if (['on', 'yes', 'true', '1'].includes(f)) value = '1';
          else if (['off', 'no', 'false', '0', ''].includes(f)) value = '0';
          else { r.ncFpm(e, 'The flag value is not understood.'); continue; }
          r.noteFpm(e, `${k} = ${e.value} written as "${value}" in options.${level}; PHP reads "1" and "0" as on and off (checked with ini_get() on PHP 8.3).`);
        }
        phpOptions[level][name] = value;
        continue;
      }
      if ((m = /^env\[(.+)\]$/.exec(k))) {
        if (e.value.includes('$')) { r.ncFpm(e, 'env[] values that read the environment of php-fpm ($NAME) are not converted. Write the value by hand.'); continue; }
        if (Object.hasOwn(st.environment, m[1]) && st.environment[m[1]] !== e.value) {
          r.ncFpm(e, `The environment variable ${m[1]} is also set by fastcgi_param with another value; the pool value is not written.`);
          continue;
        }
        st.environment[m[1]] = e.value;
        continue;
      }
      switch (k) {
        case 'pm':
        case 'pm.max_children':
        case 'pm.min_spare_servers':
        case 'pm.process_idle_timeout':
          pm[k] = e;
          break;
        case 'pm.max_requests': {
          const n = intValue(e.value);
          if (n === null) r.ncFpm(e, 'Not a number.');
          else if (n === 0) r.noteFpm(e, 'pm.max_requests = 0: nothing to write; FreeUnit has no request limit per process by default.');
          else limits.requests = n;
          break;
        }
        case 'request_terminate_timeout': {
          const s = fpmTimeSeconds(e.value);
          if (s === null) r.ncFpm(e, 'The value is not understood.');
          else if (s === 0) r.noteFpm(e, 'request_terminate_timeout = 0: nothing to write.');
          else st.timeouts.push({ seconds: s, text: `${k} = ${e.value}`, source: F, line: e.line });
          break;
        }
        case 'chdir':
          workingDirectory = e.value;
          r.noteFpm(e, `chdir written as "working_directory": "${e.value}". If the folder does not exist, PHP processes fail to start; with "spare": 0 this shows only at the first request (503), not when the config is applied.`);
          break;
        default:
          r.ncFpm(e);
      }
    }
    poolProcesses(pm, pool);
  } else if (fpmSections.length === 0) {
    r.note(F, null, 'No php-fpm pool file given: the application gets no "processes" option, so FreeUnit runs one PHP process.');
  }

  function poolProcesses(pm, poolSec) {
    const mode = pm.pm ? pm.pm.value : null;
    const maxE = pm['pm.max_children'];
    const max = maxE ? intValue(maxE.value) : null;
    const reject = (e, why) => r.ncFpm(e, why);
    if (!mode) {
      r.nc(F, poolSec.line, `[${poolSec.name}]`, 'The pool has no "pm" setting; "processes" is not written.');
      for (const k of ['pm.max_children', 'pm.min_spare_servers', 'pm.process_idle_timeout']) if (pm[k]) reject(pm[k], 'Not converted because "pm" is not set.');
      return;
    }
    if (max === null || max < 1) {
      reject(pm.pm, 'pm.max_children is missing or not a number of 1 or more; "processes" is not written.');
      if (maxE) reject(maxE, 'Not a number of 1 or more.');
      return;
    }
    if (mode === 'static') {
      appCfg.processes = max;
      for (const k of ['pm.min_spare_servers', 'pm.process_idle_timeout']) if (pm[k]) r.noteFpm(pm[k], `${k}: not used with pm = static.`);
    } else if (mode === 'dynamic') {
      const sE = pm['pm.min_spare_servers'];
      const spare = sE ? intValue(sE.value) : null;
      if (spare === null) { reject(pm.pm, 'pm = dynamic needs pm.min_spare_servers; "processes" is not written.'); return; }
      if (spare > max) { reject(sE, 'pm.min_spare_servers is larger than pm.max_children; FreeUnit refuses "spare" > "max".'); return; }
      appCfg.processes = { max, spare };
      r.noteFpm(pm.pm, `pm = dynamic written as "processes": {"max": ${max}, "spare": ${spare}}. FreeUnit stops idle processes above "spare" after "idle_timeout" (default 15 s), not by pm.max_spare_servers.`);
      if (pm['pm.process_idle_timeout']) r.noteFpm(pm['pm.process_idle_timeout'], 'pm.process_idle_timeout: not used with pm = dynamic.');
    } else if (mode === 'ondemand') {
      const procs = { max, spare: 0 };
      const iE = pm['pm.process_idle_timeout'];
      if (iE) {
        const s = fpmTimeSeconds(iE.value);
        if (s === null) reject(iE, 'The value is not understood.');
        else procs.idle_timeout = s;
      } else {
        r.noteFpm(pm.pm, 'pm.process_idle_timeout is not set; FreeUnit uses its own default "idle_timeout" of 15 s. Check the php-fpm default for your version.');
      }
      appCfg.processes = procs;
      if (pm['pm.min_spare_servers']) r.noteFpm(pm['pm.min_spare_servers'], 'pm.min_spare_servers: not used with pm = ondemand.');
    } else {
      reject(pm.pm, `pm = ${mode} is not known.`);
    }
  }

  // ---- Timeouts (fastcgi_read_timeout, request_terminate_timeout) ----------

  if (st.timeouts.length) {
    const values = new Set(st.timeouts.map((t) => t.seconds));
    if (values.size === 1) {
      limits.timeout = st.timeouts[0].seconds;
      for (const t of st.timeouts) {
        r.note(t.source, t.line, `${t.text} written as "limits": {"timeout": ${limits.timeout}}. The effect is not the same: FreeUnit cannot interrupt a running PHP script (see the FreeUnit Drupal how-to). Since FreeUnit 1.37.0 the timeout also bounds the wait for a free process.`);
      }
    } else {
      for (const t of st.timeouts) {
        r.nc(t.source, t.line, t.text, `The timeouts differ (${[...values].join(', ')} s). "limits.timeout" is not written; choose one value by hand.`);
      }
    }
  }

  // ---- Assemble -----------------------------------------------------------

  const usesPhp = st.phpLocations > 0 || st.scripts.size > 0;
  config = {};
  if (Object.keys(st.listeners).length) config.listeners = st.listeners;
  config.routes = routes;

  if (usesPhp || pool) {
    const targets = {};
    if (st.phpLocations > 0) {
      targets.direct = { root: phpRoot };
      if (st.directIndex) targets.direct.index = st.directIndex;
    }
    for (const [script, name] of st.scripts) targets[name] = { root: phpRoot, script };
    if (Object.keys(targets).length) appCfg.targets = targets;
    else {
      appCfg.root = phpRoot;
      r.note(null, null, `No route step passes requests to applications/${app}. It is written with "root" only.`);
    }
    if (Object.keys(limits).length) appCfg.limits = limits;
    const o = {};
    if (opt.phpIni) o.file = opt.phpIni;
    if (Object.keys(phpOptions.admin).length) o.admin = phpOptions.admin;
    if (Object.keys(phpOptions.user).length) o.user = phpOptions.user;
    if (Object.keys(o).length) appCfg.options = o;
    const env = { ...st.environment };
    if (opt.phpIniScanDir !== null) env.PHP_INI_SCAN_DIR = opt.phpIniScanDir;
    if (Object.keys(env).length) appCfg.environment = env;
    if (workingDirectory) appCfg.working_directory = workingDirectory;
    config.applications = { [app]: appCfg };
  }

  if (Object.keys(st.http).length) config.settings = { http: st.http };
  if (st.accessLog !== undefined) config.access_log = st.accessLog;

  return result();
}

function sortByLine(list, order) {
  const rank = (s) => { const i = order.indexOf(s); return i === -1 ? order.length : i; };
  return list
    .map((x, i) => ({ x, i }))
    .sort((a, b) => rank(a.x.source) - rank(b.x.source) || (a.x.line || 0) - (b.x.line || 0) || a.i - b.i)
    .map((y) => y.x);
}
