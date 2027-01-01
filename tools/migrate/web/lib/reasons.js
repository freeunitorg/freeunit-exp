// SPDX-License-Identifier: Apache-2.0
//
// Why a directive is not converted.  The texts go into the
// "notConverted" list that the converter prints for the human.

const NO_MEMBER = 'FreeUnit has no config option for this.';
const BUFFERS = 'Buffer tuning for FastCGI has no FreeUnit equal: FreeUnit runs PHP itself, without FastCGI.';
const LIMIT = 'FreeUnit has no request or connection limits. Put a proxy in front of FreeUnit if you need them.';
const AUTH = 'FreeUnit has no HTTP basic authentication. Do it in the application or in a proxy in front.';
const CACHE = 'FreeUnit has no response cache.';
const TLS = 'TLS needs a certificate bundle that you upload to /certificates first; then set "tls": {"certificate": "NAME"} on the listener. The converter cannot upload it.';
const XACCEL = 'X-Accel-Redirect and other X-Accel headers have no FreeUnit equal.';
const GZIP = 'Not converted: "settings.http.compression" needs "types" and "compressors", and needs a FreeUnit build with compression support (not checked). Write it by hand.';
const REWRITE = 'nginx rewrite rules are not converted. FreeUnit has a "rewrite" action, but v0 does not map regex captures to it (not checked). Write the rule by hand as a route step.';
const STATUS = 'Use the FreeUnit status API (GET /status on the control socket) instead.';

export const NGINX_REASONS = {
  rewrite: REWRITE,
  if: 'nginx "if" has no FreeUnit equal. Write the condition by hand as "match" options of a route step.',
  set: 'nginx variables made with "set" have no FreeUnit equal.',
  map: '"map" has no FreeUnit equal.',
  auth_basic: AUTH,
  auth_basic_user_file: AUTH,
  auth_request: AUTH,
  limit_req: LIMIT,
  limit_req_zone: LIMIT,
  limit_req_status: LIMIT,
  limit_req_log_level: LIMIT,
  limit_conn: LIMIT,
  limit_conn_zone: LIMIT,
  limit_conn_status: LIMIT,
  limit_conn_log_level: LIMIT,
  limit_rate: LIMIT,
  limit_rate_after: LIMIT,
  error_page: 'FreeUnit has no custom error pages. The application must render them.',
  internal: 'FreeUnit has no internal-only locations. Deny the path in a route step, or let the application check it.',
  fastcgi_cache: CACHE,
  fastcgi_cache_path: CACHE,
  fastcgi_cache_key: CACHE,
  fastcgi_cache_valid: CACHE,
  fastcgi_cache_bypass: CACHE,
  fastcgi_no_cache: CACHE,
  fastcgi_cache_use_stale: CACHE,
  fastcgi_cache_lock: CACHE,
  fastcgi_cache_methods: CACHE,
  proxy_cache: CACHE,
  proxy_cache_path: CACHE,
  proxy_cache_key: CACHE,
  proxy_cache_valid: CACHE,
  proxy_cache_bypass: CACHE,
  proxy_no_cache: CACHE,
  fastcgi_buffers: BUFFERS,
  fastcgi_buffer_size: BUFFERS,
  fastcgi_busy_buffers_size: BUFFERS,
  fastcgi_buffering: BUFFERS,
  fastcgi_temp_file_write_size: BUFFERS,
  fastcgi_max_temp_file_size: BUFFERS,
  fastcgi_temp_path: BUFFERS,
  fastcgi_request_buffering: BUFFERS,
  fastcgi_keep_conn: 'FreeUnit runs PHP itself, without FastCGI connections.',
  fastcgi_intercept_errors: 'FreeUnit does not replace error responses of the application.',
  fastcgi_send_timeout: 'FreeUnit has no option for this: it does not talk FastCGI to PHP.',
  fastcgi_connect_timeout: 'FreeUnit has no option for this: it does not talk FastCGI to PHP.',
  fastcgi_hide_header: 'FreeUnit has no option to hide headers of the application.',
  fastcgi_ignore_headers: NO_MEMBER,
  fastcgi_pass_header: NO_MEMBER,
  include: 'The converter does not read included files. Paste their content into the server block and run the converter again, or convert it by hand.',
  ssl: TLS,
  http2: 'FreeUnit has no HTTP/2 server (no HTTP/2 source in FreeUnit).',
  http3: 'FreeUnit has no HTTP/3 server.',
  quic_retry: 'FreeUnit has no HTTP/3 server.',
  sendfile: NO_MEMBER,
  tcp_nopush: NO_MEMBER,
  tcp_nodelay: NO_MEMBER,
  aio: NO_MEMBER,
  directio: NO_MEMBER,
  open_file_cache: NO_MEMBER,
  open_file_cache_valid: NO_MEMBER,
  open_file_cache_min_uses: NO_MEMBER,
  open_file_cache_errors: NO_MEMBER,
  log_format: 'FreeUnit "access_log" has its own "format" option with FreeUnit variables. Convert the format by hand.',
  log_not_found: NO_MEMBER,
  log_subrequest: NO_MEMBER,
  error_log: 'Not a config option in FreeUnit. Start unitd with --log FILE.',
  worker_processes: 'No equal. Leave "settings.listen_threads" unset; FreeUnit picks the number of router threads from the CPUs it may use.',
  worker_connections: NO_MEMBER,
  keepalive_requests: NO_MEMBER,
  reset_timedout_connection: NO_MEMBER,
  absolute_redirect: NO_MEMBER,
  port_in_redirect: NO_MEMBER,
  server_name_in_redirect: NO_MEMBER,
  merge_slashes: NO_MEMBER,
  charset: NO_MEMBER,
  source_charset: NO_MEMBER,
  default_type: 'Not converted. FreeUnit sets MIME types for "share" from "settings.http.static.mime_types".',
  types: 'Not converted. FreeUnit sets MIME types for "share" from "settings.http.static.mime_types".',
  autoindex: 'FreeUnit has no directory listing.',
  etag: NO_MEMBER,
  if_modified_since: NO_MEMBER,
  proxy_pass: 'v0 does not convert proxy locations. FreeUnit has a "proxy" action; write the step by hand.',
  alias: 'v0 does not convert "alias". Write a "share" step with the full path by hand.',
  return: 'This form of "return" is not converted.',
  try_files: 'This form of "try_files" is not converted.',
  location: 'This location is not converted.',
  server: 'v0 converts one server block (see the "server" option). Convert this one by hand or run the converter again for it.',
  events: 'Not a FreeUnit config option.',
  user: 'nginx "user" is not converted. Set "user" and "group" on the application if unitd runs as root.',
  pid: 'Not a config option in FreeUnit. Start unitd with --pid FILE.',
  stub_status: STATUS,
};

// Prefixes for families of directives.
const NGINX_PREFIX_REASONS = [
  ['ssl_', TLS],
  ['gzip', GZIP],
  ['brotli', 'FreeUnit compression is configured in "settings.http.compression". Write it by hand.'],
  ['proxy_', 'v0 does not convert proxy settings.'],
  ['uwsgi_', NO_MEMBER],
  ['scgi_', NO_MEMBER],
  ['memcached_', NO_MEMBER],
  ['limit_', LIMIT],
  ['auth_', AUTH],
  ['open_file_cache', NO_MEMBER],
  ['fastcgi_cache', CACHE],
  ['real_ip', 'Not converted.'],
];

export const UNKNOWN = 'The converter does not know this directive. Check it by hand.';

export function nginxReason(name, args = []) {
  if (args.some((a) => /x-accel-/i.test(a))) return XACCEL;
  if (Object.hasOwn(NGINX_REASONS, name)) return NGINX_REASONS[name];
  for (const [prefix, reason] of NGINX_PREFIX_REASONS) {
    if (name.startsWith(prefix)) return reason;
  }
  return UNKNOWN;
}

// php-fpm pool and global keys.
const FPM_LISTEN = 'FreeUnit starts PHP itself; there is no FastCGI socket to listen on.';

export const FPM_REASONS = {
  'pm.start_servers': 'FreeUnit has no option for the number of processes at start. "processes.spare" sets how many idle processes it keeps.',
  'pm.max_spare_servers': 'FreeUnit has no maximum of idle processes. It stops idle processes above "spare" after "processes.idle_timeout".',
  'pm.max_spawn_rate': NO_MEMBER,
  'pm.status_path': STATUS,
  'pm.status_listen': STATUS,
  'ping.path': STATUS,
  'ping.response': STATUS,
  slowlog: 'FreeUnit has no slow request log.',
  request_slowlog_timeout: 'FreeUnit has no slow request log.',
  request_slowlog_trace_depth: 'FreeUnit has no slow request log.',
  request_terminate_timeout_track_finished: NO_MEMBER,
  'security.limit_extensions': 'No option. In FreeUnit the route steps decide which .php files run; keep the allow-list of PHP entry points in the routes.',
  chroot: 'Not converted. FreeUnit has "isolation.rootfs" for applications, which works differently. Write it by hand.',
  catch_workers_output: 'Not converted. FreeUnit has "stdout" and "stderr" options on the application to name files for the output of PHP.',
  decorate_workers_output: NO_MEMBER,
  'access.log': 'FreeUnit has one global "access_log"; there is no access log per pool.',
  'access.format': 'FreeUnit has one global "access_log"; there is no access log per pool.',
  'access.suppress_path[]': 'FreeUnit has one global "access_log"; there is no access log per pool.',
  'process.priority': NO_MEMBER,
  'process.dumpable': NO_MEMBER,
  prefix: NO_MEMBER,
  include: 'The converter does not read included files. Convert their content by hand.',
  user: 'Not written: "user" and "group" on the application work only when unitd runs as root (not checked here). Add "user": "NAME" and "group": "NAME" to the application by hand if it does.',
  group: 'Not written: "user" and "group" on the application work only when unitd runs as root (not checked here). Add "user": "NAME" and "group": "NAME" to the application by hand if it does.',
  clear_env: 'Not converted: how FreeUnit passes the environment of unitd to PHP was not checked. List each variable PHP needs in the "environment" option of the application.',
  error_log: 'Not a config option in FreeUnit. Start unitd with --log FILE.',
  daemonize: 'Not a config option in FreeUnit. Start unitd with --no-daemon to keep it in the foreground.',
  pid: 'Not a config option in FreeUnit. Start unitd with --pid FILE.',
};

export function fpmReason(key) {
  if (key === 'listen' || key.startsWith('listen.')) return FPM_LISTEN;
  if (key.startsWith('rlimit_')) return 'FreeUnit has no resource limits per application. Set them on the unitd service (for example in systemd).';
  if (Object.hasOwn(FPM_REASONS, key)) return FPM_REASONS[key];
  return UNKNOWN;
}
