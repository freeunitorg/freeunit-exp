// SPDX-License-Identifier: Apache-2.0
//
// NGINX Unit config -> list of what changes in FreeUnit.  No file system,
// no network.  It is a list of known changes, not a validator: only a real
// unitd can say that a config is valid.
//
// Sources: CHANGES and src/nxt_conf_validation.c of this repository.

export const LAST_UNIT = '1.35.0';
// The last FreeUnit release that the rules cover.
export const TARGET = '1.37.4';

const INT32_MAX = 2147483647;
const MAX_SECONDS = Math.floor(INT32_MAX / 1000);

const isObject = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);
const obj = (v) => (isObject(v) ? v : {});
const list = (v) => (Array.isArray(v) ? v : [v]);
const esc = (key) => String(key).replaceAll('~', '~0').replaceAll('/', '~1');

// A string option can be one value or an array; give each its own path.
function strings(value, path) {
  const all = Array.isArray(value)
    ? value.map((v, i) => ({ value: v, path: `${path}/${i}` }))
    : [{ value, path }];
  return all.filter((x) => typeof x.value === 'string');
}

export function parseVersion(text) {
  const m = /^(\d+)\.(\d+)\.(\d+)$/.exec(text);
  return m && m.slice(1).map(Number);
}

export function compareVersions(a, b) {
  const x = parseVersion(a);
  const y = parseVersion(b);
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] - y[i];
  return 0;
}

// Options that FreeUnit refuses when they are empty or hold a NUL byte.
const C_STRINGS = {
  common: ['user', 'group', 'working_directory', 'stdout', 'stderr'],
  external: ['executable'],
  python: ['home'],
  perl: ['script'],
  java: ['webapp', 'unit_jars'],
  wasm: ['module', 'request_handler', 'malloc_handler', 'free_handler',
    'module_init_handler', 'module_end_handler', 'request_init_handler',
    'request_end_handler', 'response_end_handler'],
  'wasm-wasi-component': ['component'],
};

// Variables whose value is still used as before in "rewrite" and "pass".
const PLAIN_VARS = new Set(['request_uri', 'dollar']);

function changedTemplate(text) {
  if (text.includes('`')) return true;
  const vars = [...text.matchAll(/\$\{?(\w+)/g)].map((m) => m[1]);
  return vars.some((name) => !PLAIN_VARS.has(name));
}

// "php 8.3" -> "php"
const appType = (app) => String(app.type ?? '').split(' ')[0];

function resolvesToRoot(path) {
  let depth = 0;
  for (const part of path.split('/')) {
    if (part === '..') depth = Math.max(0, depth - 1);
    else if (part !== '' && part !== '.') depth++;
  }
  return depth === 0;
}

function checkRange(add, value, path, { min = 0, max, since = '1.37.1' }) {
  if (typeof value !== 'number') return;
  if (value >= min && (max === undefined || value <= max)) return;
  const range = max === undefined ? `${min} or more` : `from ${min} to ${max}`;
  add.refused('number-range', since, path, 'kept',
    `The number ${value} is out of range.`, `Use a number ${range}.`);
}

function checkCString(add, value, path) {
  if (typeof value !== 'string') return;
  if (value !== '' && !value.includes('\0')) return;
  add.refused('empty-string', '1.36.0', path, 'lost',
    value === '' ? 'The value is empty.' : 'The value holds a NUL byte.',
    'Write a real value, or remove the option.');
}

// A value that FreeUnit 1.37.4 accepts with a warning and 1.38 refuses.
function deprecated(add, path, text, fix) {
  add.warned('refused-in-1.38', '1.37.4', path,
    `${text} FreeUnit 1.37.4 accepts it and logs a warning. 1.38 will refuse the config.`, fix);
}

// unitd cannot read "10.0.0/8" and uses 255.0.0.0/8 for it. Prefix 0 matches
// any address, and prefix 32 was always refused.
const badAddress = (text) => {
  const m = /^!?([^:/[\]-]*)\/(\d+)(:.*)?$/.exec(text);
  return m !== null && Number(m[2]) > 0 && Number(m[2]) < 32
    && !(/^\d+\.\d+\.\d+\.\d+$/.test(m[1]) && m[1].split('.').every((n) => Number(n) <= 255));
};

// The same escapes as nxt_conf_vldt_byte_escape(): one byte from 80 to FF.
function byteEscape(pattern) {
  if (/^(\(\*[^)]*\))*\(\*UTF\)/.test(pattern)) return undefined;
  for (const [all, hex, braced, octal] of
    pattern.matchAll(/\\(?:x([0-9a-f]{2})|x\{([0-9a-f]+)\}|([23][0-7]{2})|[^])/gi)) {
    const n = octal ? parseInt(octal, 8) : parseInt(hex ?? braced, 16);
    if (n >= 0x80 && n <= 0xff) return all;
  }
  return undefined;
}

function checkMatch(add, match, path) {
  checkHost(add, match, path);
  for (const k of ['source', 'destination']) {
    strings(obj(match)[k], `${path}/${k}`).filter((x) => badAddress(x.value))
      .forEach((x) => add.warned('address-malformed', '1.37.4', x.path,
        'The IPv4 address is not correct. It never matched the network that it seems to name. The log now has a warning.',
        'Write all four numbers, for example "10.0.0.0/8". Check each rule that denies access with this address.'));
  }
  // Each option can hold a regex: a string, or strings in arrays and objects.
  const walk = (value, at) => {
    if (typeof value === 'string') {
      const m = /^!?~([^]*)$/.exec(value);
      const escape = m && byteEscape(m[1]);
      if (escape) {
        add.warned('regex-byte', '1.37.4', at,
          `"${escape}" in the regex is a byte. FreeUnit 1.37.4 logs a warning. In 1.38 it is a character, and the regex will match other requests.`,
          'Write the character itself, or "[^\\x00-\\x7f]+" for any that is not ASCII. Check each rule that denies access.');
      }
    } else if (value !== null && typeof value === 'object') {
      for (const [k, v] of Object.entries(value)) walk(v, `${at}/${esc(k)}`);
    }
  };
  walk(match, path);
}

function checkHttp(add, config) {
  const http = obj(obj(config.settings).http);
  const at = '/settings/http';

  if (http.idle_timeout === undefined) {
    add.changed('idle-timeout-default', '1.35.4', `${at}/idle_timeout`,
      'The option is not set. The default is now 30 seconds. It was 180 seconds.',
      'To keep the old value, set "idle_timeout": 180. Compare it with the keep-alive time of your load balancer.');
  }
  for (const k of ['header_read_timeout', 'body_read_timeout', 'send_timeout', 'idle_timeout']) {
    checkRange(add, http[k], `${at}/${k}`, { max: MAX_SECONDS });
  }
  for (const k of ['large_header_buffer_size', 'large_header_buffers', 'body_buffer_size', 'max_body_size']) {
    checkRange(add, http[k], `${at}/${k}`, {});
  }
  const ws = obj(http.websocket);
  for (const k of ['read_timeout', 'keepalive_interval']) {
    checkRange(add, ws[k], `${at}/websocket/${k}`, { max: MAX_SECONDS });
  }
  checkRange(add, ws.max_frame_size, `${at}/websocket/max_frame_size`, {});

  if (isObject(http.compression)) {
    const c = http.compression;
    const p = `${at}/compression`;
    if (c.compressors === undefined) {
      add.refused('compression-empty', '1.37.2', `${p}/compressors`, 'kept',
        '"compression" has no "compressors". Nothing was compressed.',
        'Add "compressors", or remove "compression".');
    } else {
      add.changed('compression-unknown-length', '1.37.2', p,
        'A response of unknown length (for example, PHP output with no Content-Length) is now compressed. "min_length" does not apply to it.',
        'Test streamed responses. Each open stream uses memory for its compressor.');
      const many = Array.isArray(c.compressors);
      list(c.compressors).forEach((x, i) => {
        const q = many ? `${p}/compressors/${i}` : `${p}/compressors`;
        checkRange(add, obj(x).level, `${q}/level`, { min: -INT32_MAX - 1, max: INT32_MAX });
        checkRange(add, obj(x).min_length, `${q}/min_length`, {});
      });
    }
  }
}

function checkSettings(add, config) {
  const settings = obj(config.settings);
  if (settings.listen_threads === undefined) {
    add.changed('listen-threads-default', '1.37.0', '/settings/listen_threads',
      'The option is not set. On Linux, the default is now at most the cgroup v2 CPU limit of unitd. It was the number of CPUs.',
      'Nothing to do in most cases. To keep a fixed number, set "listen_threads".');
  }
  strings(settings.js_module, '/settings/js_module')
    .forEach((x) => checkCString(add, x.value, x.path));

  if (isObject(settings.telemetry)) {
    const p = '/settings/telemetry';
    const size = settings.telemetry.batch_size;
    if (typeof size === 'number' && size > 65536) {
      add.refused('telemetry-batch-size', '1.36.0', `${p}/batch_size`, 'lost',
        `The number ${size} is more than 65536.`, 'Use a number from 1 to 65536.');
    }
    add.changed('telemetry-service-name', '1.36.0', p,
      'The default service name is now "FreeUnit". It was "NGINX Unit".',
      'Change dashboards and alerts that use the old name.');
    add.changed('telemetry-integers', '1.36.1', p,
      'The attributes "http.response.status_code" and "http.request.body.size" are now integers. They were strings.',
      'Change queries that compare them with strings.');
    add.changed('telemetry-parent', '1.37.0', p,
      'The application now gets a "traceparent" that names the span of FreeUnit. It got the one of the client.',
      'Application spans are now children of the FreeUnit span.');
  }
}

function checkListeners(add, config) {
  for (const [name, listener] of Object.entries(obj(config.listeners))) {
    const p = `/listeners/${esc(name)}`;
    checkPass(add, obj(listener).pass, `${p}/pass`);
    strings(obj(obj(listener).tls).certificate, `${p}/tls/certificate`)
      .forEach((x) => checkCString(add, x.value, x.path));
  }
}

function checkPass(add, pass, path) {
  if (typeof pass === 'string' && changedTemplate(pass)) {
    add.changed('pass-variable', '1.37.3', path,
      'The value of a variable is now used as data. "%XX" in it is not decoded, and it cannot select a name that holds "/".',
      'Test requests with encoded characters. A name that is not found answers 404.');
  }
}

function checkAction(add, action, path) {
  if (!isObject(action)) return;
  checkPass(add, action.pass, `${path}/pass`);

  if (typeof action.rewrite === 'string') {
    const p = `${path}/rewrite`;
    if (changedTemplate(action.rewrite)) {
      add.changed('rewrite-variable', '1.37.3', p,
        'The value of a variable is now used as data. "%XX" in it is not decoded, and "?" or "#" in it does not end the path.',
        'Test requests with encoded characters. With "proxy", the upstream gets the query of the request.');
    }
    if (!action.rewrite.startsWith('/')) {
      add.changed('rewrite-no-slash', '1.37.3', p,
        'A result that is empty or does not start with "/" now answers 500.',
        'Make sure that the result always starts with "/".');
    }
  }

  strings(action.index, `${path}/index`)
    .filter((x) => x.value.includes('\0'))
    .forEach((x) => add.refused('index-nul', '1.37.0', x.path, 'lost',
      'The value holds a NUL byte.', 'Remove the NUL byte.'));

  if (action.types !== undefined) {
    const hits = strings(action.types, `${path}/types`)
      .filter((x) => /^!?image\/(\*|svg\+xml)$/.test(x.value));
    for (const x of hits) {
      add.changed('types-svgz', '1.37.0', x.path,
        'A .svgz file now has the type "image/svg+xml", so this pattern matches it. It had no type.',
        'Check that this is what you want for .svgz files.');
    }
  }

  for (const [name, value] of Object.entries(obj(action.response_headers))) {
    const p = `${path}/response_headers/${esc(name)}`;
    if (!/^[!#$%&'*+\-.^_`|~0-9A-Za-z]*$/.test(name)) {
      add.refused('header-name', '1.36.0', p, 'lost',
        'The header name has a character that is not allowed.', 'Correct the name.');
    } else if (/^(content-length|transfer-encoding)$/i.test(name)) {
      add.refused('header-length', '1.37.2', p, 'kept',
        'FreeUnit sets the length of the body itself. An old stored config keeps this header, but it is not sent.',
        'Remove this header.');
    } else if (typeof value === 'string' && /[\x00-\x08\x0a-\x1f\x7f]/.test(value)) {
      add.refused('header-control-char', '1.36.0', p, 'lost',
        'The header value has a control character.', 'Remove it.');
    }
  }

  if (action.proxy !== undefined) {
    add.changed('proxy-read-ahead', '1.37.4', `${path}/proxy`,
      'FreeUnit now reads at most about 1 MB ahead of the client. With a slow client, the upstream waits too.',
      'If large downloads are cut, increase the send timeout of the upstream.');
  }

  const { fallback } = action;
  if (isObject(fallback) && !/^routes(\/|$)/.test(fallback.pass ?? '')) {
    const lost = Object.keys(obj(action.response_headers));
    if (lost.length) {
      add.changed('fallback-headers', '1.37.4', `${path}/fallback`,
        `For methods other than GET and HEAD, the fallback now uses only its own "response_headers". It does not get those of the "share": ${lost.join(', ')}.`,
        'Copy the headers that you still need to the fallback, for example security headers.');
    }
  }
  checkAction(add, fallback, `${path}/fallback`);
}

function checkHost(add, match, path) {
  for (const { value, path: p } of strings(obj(match).host, `${path}/host`)) {
    const pattern = value.replace(/^!/, '');
    if (pattern.startsWith('~') || /^[\x00-\x7f]*$/.test(pattern)) continue;
    if (pattern.split('.').some((l) => l.includes('*') && /[^\x00-\x7f]/.test(l))) {
      add.refused('host-wildcard', '1.37.2', p, 'kept',
        'A wildcard is part of a label that is not ASCII.',
        'Write the name in punycode ("xn--..."), or make the wildcard a label of its own.');
    } else {
      add.changed('host-punycode', '1.37.2', p,
        'A host name in Unicode is now changed to punycode. It matches what a browser sends. It no longer matches raw UTF-8.',
        'Write the name in lowercase.');
    }
  }
}

function checkRoutes(add, config) {
  const { routes } = config;
  const groups = Array.isArray(routes)
    ? [['/routes', routes]]
    : Object.entries(obj(routes)).map(([k, v]) => [`/routes/${esc(k)}`, v]);
  for (const [path, steps] of groups) {
    if (!Array.isArray(steps)) continue;
    steps.forEach((step, i) => {
      const { match, action } = obj(step);
      checkAction(add, action, `${path}/${i}/action`);
      if (match === undefined) return;
      if (Array.isArray(match)) match.forEach((m, j) => checkMatch(add, m, `${path}/${i}/match/${j}`));
      else checkMatch(add, match, `${path}/${i}/match`);
    });
  }
}

function checkApplications(add, config) {
  for (const [name, app] of Object.entries(obj(config.applications))) {
    if (!isObject(app)) continue;
    const p = `/applications/${esc(name)}`;
    const type = appType(app);

    for (const k of [...C_STRINGS.common, ...(Object.hasOwn(C_STRINGS, type) ? C_STRINGS[type] : [])]) {
      checkCString(add, app[k], `${p}/${k}`);
    }
    if (type === 'php') {
      checkCString(add, obj(app.options).file, `${p}/options/file`);
      const targets = isObject(app.targets)
        ? Object.entries(app.targets).map(([k, t]) => [`${p}/targets/${esc(k)}`, t])
        : [[p, app]];
      for (const [path, t] of targets) {
        if (typeof obj(t).index === 'string' && t.index.includes('\0')) {
          add.refused('index-nul', '1.37.0', `${path}/index`, 'lost',
            'The value holds a NUL byte.', 'Remove the NUL byte.');
        }
      }
    }
    checkRange(add, app.thread_stack_size, `${p}/thread_stack_size`, { max: INT32_MAX });

    const limits = obj(app.limits);
    checkRange(add, limits.timeout, `${p}/limits/timeout`, { max: MAX_SECONDS });
    checkRange(add, limits.requests, `${p}/limits/requests`, { max: INT32_MAX });
    checkRange(add, limits.shm, `${p}/limits/shm`, { max: 4294967295 });
    if (limits.timeout > 0) {
      add.changed('limits-timeout-queue', '1.37.0', `${p}/limits/timeout`,
        'The limit now includes the time that a request waits for an application process.',
        'If requests wait in the queue under load, use a larger value or more processes.');
    }

    const { rootfs, cgroup } = obj(app.isolation);
    const cgpath = obj(cgroup).path;
    if (typeof cgpath === 'string' && cgpath.includes('\0')) {
      add.refused('cgroup-nul', '1.36.0', `${p}/isolation/cgroup/path`, 'lost',
        'The value holds a NUL byte.', 'Remove the NUL byte.');
    }
    if (typeof rootfs === 'string'
        && (!rootfs.startsWith('/') || rootfs.includes('\0') || resolvesToRoot(rootfs))) {
      add.refused('rootfs', '1.36.0', `${p}/isolation/rootfs`, 'lost',
        'The path is not absolute, or it is the same as "/".',
        'Use an absolute path to the new root directory.');
    }

    if (typeof rootfs === 'string') {
      add.changed('rootfs-mounts', '1.37.4', `${p}/isolation/rootfs`,
        'The mounts are now made in a mount namespace of the application. The host does not see them, and applications with the same rootfs do not share /tmp.',
        'Use another directory for files that applications share. If the log says that the host refuses the namespace, correct that: 1.38 will not start the application.');
    }
    for (const k of ['uidmap', 'gidmap']) {
      const maps = obj(app.isolation)[k];
      (Array.isArray(maps) ? maps : []).forEach((m, i) => {
        for (const [f, n] of Object.entries(obj(m))) {
          if (typeof n === 'number' && (n < 0 || n > 4294967295)) {
            deprecated(add, `${p}/isolation/${k}/${i}/${f}`,
              `The number ${n} is out of range.`, 'Use a number from 0 to 4294967295.');
          }
        }
      });
    }

    if (type === 'python') {
      const targets = Object.entries(obj(app.targets)).map(([k, t]) => [`${p}/targets/${esc(k)}`, obj(t)]);
      for (const [path, t] of [[p, app], ...targets]) {
        for (const k of ['module', 'callable']) {
          if (typeof t[k] === 'string' && (t[k] === '' || t[k].includes('\0'))) {
            deprecated(add, `${path}/${k}`, 'The value is empty or holds a NUL byte.',
              'Write a real name, or remove the option.');
          }
        }
      }
    }
    if (type === 'wasm' || type === 'wasm-wasi-component') {
      const dirs = obj(app.access).filesystem;
      (Array.isArray(dirs) ? dirs : []).forEach((d, i) => {
        if (typeof d !== 'string' || d.includes('\0')) {
          deprecated(add, `${p}/access/filesystem/${i}`,
            'The entry is not a string, or it holds a NUL byte.', 'Write a path, or remove the entry.');
        }
      });
    }

    if (type === 'external') {
      add.changed('external-rebuild', null, `${p}/type`,
        'A Go or Node.js application does not start when its libunit has another version than unitd.',
        'Build it again: Go with the FreeUnit "unit" package, Node.js with the FreeUnit "unit-http" module.');
    }
    if (type === 'java') {
      add.changed('java-paths', '1.37.3', `${p}/type`,
        '"." and ".." segments and repeated slashes are removed before the servlet mapping. A path below WEB-INF or META-INF answers 404.',
        'Test filters and servlets that use getServletPath() or getPathInfo().');
      add.changed('java-local-port', '1.37.4', `${p}/type`,
        'request.getLocalPort() returns the port of the listener. It returned 80 for each IPv4 listener.',
        'Test an application that builds links with this port.');
    }
    if (type === 'wasm-wasi-component') {
      add.changed('wasm-outbound-http', '1.36.1', `${p}/type`,
        'A component cannot send HTTP requests. The call fails with HttpRequestDenied.',
        'Do not move a component that needs outgoing HTTP.');
    }
  }
}

function checkAccessLog(add, config) {
  const log = config.access_log;
  if (typeof log === 'string') return checkCString(add, log, '/access_log');
  if (!isObject(log)) return undefined;
  if (typeof log.path === 'string' && log.path.includes('\0')) checkCString(add, log.path, '/access_log/path');
  const formats = isObject(log.format) ? Object.values(log.format) : [log.format];
  const secret = /\$\{?(response_)?header_(authorization|proxy_authorization|cookie|set_cookie)\b/i;
  if (formats.some((f) => typeof f === 'string' && secret.test(f))) {
    add.changed('access-log-secret', '1.37.1', '/access_log/format',
      'unitd now writes a warning, because the log holds a token or a cookie. The log line is the same.',
      'Remove this header from the format if you do not need it.');
  }
  return undefined;
}

// Changes that a config file does not show.
export const OUTSIDE = [
  ['1.36.0', 'Debian packages: "unit" is now "freeunit", "unit-php" is "freeunit-php8.x", and so on. They replace the "unit" packages. New names: /usr/sbin/freeunitd, control.freeunit.sock, /var/lib/freeunit, /var/log/freeunit.log, and the service. Copy your config with GET /config before the change.'],
  ['1.35.1', 'Docker images: "unit:1.x-php8.4" is now "ghcr.io/freeunitorg/freeunit:latest-php-8.4". The socket, state and log paths in the images are the same as in NGINX Unit.'],
  ['1.36.0', 'Control socket: only root and the user of unitd can use it. From 1.37.0, also --control-user and --control-group.'],
  ['1.37.0', 'unitctl reads JSON only. It does not read JSON5, hjson or YAML.'],
  ['1.37.0', 'Certificates: a bundle whose key does not belong to its first certificate is refused at upload, and is not loaded from an old state directory.'],
  ['1.37.0', 'A request whose Accept-Encoding refuses "identity" can get 406.'],
  ['1.37.3', 'A request target with a raw space or a control character gets 400. An empty host in the Host header gets 400.'],
  ['1.37.4', 'unitd exits with status 1 when it cannot create the pid file. Make the path writable, or use --pid none.'],
  ['1.37.4', 'Control API: a certificate or a JS module that the stored config names cannot be deleted. First change the config, then delete it.'],
  ['1.37.4', 'Docker images: 1.38 will apply the files of /docker-entrypoint.d/ in name order. With more than one .json file there, each file replaces the whole config. Keep one.'],
];

/**
 * @param {object} config  the value of GET /config
 * @param {string} from    the version that runs now, "1.34.2"
 * @returns {{findings: object[], outside: object[], notes: string[]}}
 */
export function checkUnitConfig(config, from) {
  if (!parseVersion(from)) throw new TypeError(`"${from}" is not a version like 1.34.2`);
  if (compareVersions(from, TARGET) > 0) {
    throw new RangeError(`this tool knows the changes up to ${TARGET}, not ${from}`);
  }
  if (!isObject(config)) throw new TypeError('the config is not a JSON object');

  // "since: null" is for a change that each new version needs.
  const isNew = (since) => compareVersions(since ?? TARGET, from) > 0;
  const findings = [];
  const push = (f) => { if (isNew(f.since)) findings.push(f); };
  const add = {
    refused: (id, since, path, atStart, text, fix) => push({ level: 'refused', id, since, path, atStart, text, fix }),
    changed: (id, since, path, text, fix) => push({ level: 'changed', id, since, path, text, fix }),
    // As "changed", and unitd logs a warning when it gets the config.
    warned: (id, since, path, text, fix) => push({ level: 'changed', id, since, path, warned: true, text, fix }),
  };

  checkListeners(add, config);
  checkRoutes(add, config);
  checkApplications(add, config);
  checkHttp(add, config);
  checkSettings(add, config);
  checkAccessLog(add, config);
  findings.sort((a, b) => (a.level === b.level ? 0 : a.level === 'refused' ? -1 : 1));

  const notes = [];
  if (compareVersions(from, LAST_UNIT) < 0) {
    notes.push(`Changes between NGINX Unit ${from} and ${LAST_UNIT} are not in this list. Read the CHANGES file for them.`);
  }
  notes.push('This list is not a validation. Send the config to a throwaway unitd of the new version before you upgrade.');
  return {
    findings,
    outside: OUTSIDE.filter(([since]) => isNew(since)).map(([since, text]) => ({ since, text })),
    notes,
  };
}
