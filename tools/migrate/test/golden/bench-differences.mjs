// SPDX-License-Identifier: Apache-2.0
//
// The intended differences between the converter output for the bench pair
// (fixtures/bench/nginx.conf + php-fpm.conf) and the project's own
// fixtures/bench/freeunit.json.  The golden test applies these operations
// to freeunit.json and expects the converter output to be equal to the
// result.  Each entry says why the converter differs.

export const BENCH_DIFFERENCES = [
  {
    op: 'add',
    path: '/routes/0',
    value: { match: { uri: ['/favicon.ico', '/robots.txt'] }, action: { share: '/app/web$uri' } },
    reason: 'nginx.conf has "location = /favicon.ico" and "location = /robots.txt" without try_files: nginx serves the file or answers 404. The converter keeps them as a share step without fallback. freeunit.json drops them, so a missing file goes to index.php.',
  },
  {
    op: 'add',
    path: '/routes/1',
    value: {
      match: { uri: '~(?i)\\.(css|gif|ico|jpeg|jpg|js|png|svg|webp|woff|woff2)$' },
      action: {
        share: '/app/web$uri',
        response_headers: { Expires: 'Thu, 31 Dec 2037 23:55:55 GMT', 'Cache-Control': 'max-age=315360000' },
      },
    },
    reason: 'nginx.conf has a "~*" static-file location with "expires max" and no try_files. The converter writes a share step with the cache headers and without fallback. freeunit.json drops the location and the headers.',
  },
  {
    op: 'replace',
    path: '/routes/2/match/uri',
    value: '~\\.php$|^/update.php',
    reason: 'The converter keeps the regex of the nginx PHP location. freeunit.json uses the globs "*.php" and "*.php/*". With the regex, /x.php/y goes to the share and then index.php, as in nginx; with the globs it goes to the "direct" target.',
  },
  {
    op: 'add',
    path: '/settings/http/server_version',
    value: false,
    reason: 'nginx.conf has "server_tokens off". freeunit.json does not set "server_version".',
  },
  {
    op: 'remove',
    path: '/applications/drupal/options',
    reason: 'freeunit.json sets opcache.enable and opcache.validate_timestamps. Neither input file has them (the benchmark sets them in another place), so the converter does not write them.',
  },
];
