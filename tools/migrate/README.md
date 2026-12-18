# nginx2freeunit: converter v0

Converts one nginx `server { }` block and one php-fpm pool file to a
FreeUnit JSON config. Drupal sites are the first target.

The rule of the tool: **it never guesses silently.** Each directive is
either written to the config, or listed as "not converted" with its file
and line, or explained in a note. Check the list by hand, then test the
config with a real `unitd` (see [Validate](#validate-with-a-real-unitd)).

Pure JavaScript, no dependencies, no build step. Needs Node.js 22 or later
for the command line and the tests. The core in `src/` runs unchanged in a
browser.

## Use it

```console
$ node bin/nginx2freeunit.mjs --nginx site.conf --fpm www.conf > config.json
```

The JSON config goes to stdout (or to `--out FILE`). The not-converted
list and the notes go to stderr.

| Option | Meaning |
|---|---|
| `--nginx FILE` | nginx file with a server block (required). A full `nginx.conf` with `http { server { } }` also works. |
| `--fpm FILE` | php-fpm pool file. Without it, the application gets no `processes` option. |
| `--root DIR` | Document root to write instead of the nginx `root`. Use it when the files live in another place on the FreeUnit host. |
| `--out FILE` | Write the config to FILE. |
| `--app NAME` | Application name (default `drupal`). |
| `--profile drupal` | Add the route rules of the Drupal recipe. See [Profile drupal](#profile-drupal). Default: no profile. |
| `--server N` | Convert server block number N, counting from 0 (default 0). |
| `--pool NAME` | Convert this pool (default: the first pool that is not `[global]`). |
| `--deny-status CODE` | Status for `deny all;`. The default is 404, as in the Drupal recipe. This default is decided; nginx answers 403, so use `--deny-status 403` to keep the nginx status. |
| `--php-ini FILE` | Write `"options": {"file": FILE}`. |
| `--php-ini-scan-dir DIR` | Write `environment.PHP_INI_SCAN_DIR`. |
| `--report FILE` | Also write `{notConverted, notes}` as JSON. |
| `--quiet` | Print only the not-converted list, no notes. |

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Converted. Nothing is in the not-converted list. |
| 1 | Usage error, file error or parse error. No config is printed. |
| 2 | Converted, but some directives are not converted. The config is printed; the list on stderr says what to do by hand. |

Most real files give 2: they have `log_not_found`, `fastcgi_param` lines
and other directives with no FreeUnit equal. Exit code 2 does not mean the
config is broken. It means "read the list".

### Example (the project's benchmark pair)

```console
$ node bin/nginx2freeunit.mjs --nginx test/fixtures/bench/nginx.conf \
      --fpm test/fixtures/bench/php-fpm.conf --quiet > config.json
Not converted (37). Check each one by hand:
  nginx.conf:7: index index.php;
      Not converted: nginx tries this list for directory URIs. ...
  nginx.conf:14: keepalive_requests 10000;
      FreeUnit has no config option for this.
  ...
  php-fpm.conf:14: security.limit_extensions = .php
      No option. In FreeUnit the route steps decide which .php files run; ...
$ echo $?
2
```

### As a library

```js
import { convert } from './src/index.js';

const { config, notConverted, notes, errors } = convert({
  nginx: nginxText,
  fpm: poolText,                // optional
  options: { appName: 'drupal', profile: 'drupal', root: '/var/www/site/web' },
});
// notConverted: [{source, line, directive, reason}]
// notes:        [{source, line, text}]
// errors:       [{source, line, message}]   (config is null when not empty)
```

`options` also takes `server`, `pool`, `denyStatus`, `phpIni`,
`phpIniScanDir`, and `nginxName` / `fpmName` (the file names used in the
reports). The defaults are in `DEFAULT_OPTIONS` in `src/convert.js`:
`appName` is `drupal`, `profile` is `null` (no profile), `denyStatus` is
404.

## Web page

`web/index.html` is a static page. It imports the same core from
`web/lib/`, converts in the browser and sends nothing anywhere. It has
three bundled samples (the fixtures below). The bench and DDEV samples
turn on the "drupal" profile. "Empty: paste your own" sets the profile to
None; choose it under Options. The application name is `drupal` by
default.

Files the page needs at runtime, all in `web/`:

```
index.html
lib/index.js   lib/convert.js   lib/nginx.js   lib/fpm.js
lib/reasons.js lib/units.js     lib/profiles.js lib/samples.js
```

`web/lib/` is a copy of `src/` plus `samples.js` (the fixtures as a
module). After a change in `src/` or in the sample fixtures, run:

```console
$ node scripts/sync-web.mjs
```

`test/web.test.mjs` fails when `web/lib/` is out of date. Browsers load ES
modules only over HTTP, not from `file://`; serve the `web/` folder with
any static web server.

## What is converted

"Written" means the value goes into the config. "Listed" means it goes
into the not-converted list. "Note" means nothing is written and a note
says why.

### Listeners

| nginx | FreeUnit | |
|---|---|---|
| `listen 80;`, `listen 1.2.3.4:80;`, `listen [::]:80;` | `"listeners": {"*:80": {"pass": "routes"}}` | written |
| `listen ... backlog=N` | listener `backlog` | written |
| `listen ... default_server` | nothing (one server block serves all requests) | note |
| `listen ... ssl`, `ssl_*` | TLS needs a certificate bundle upload first | listed |
| `listen ... http2`, `http2 on`, `quic`, `http3` | no HTTP/2 or HTTP/3 server in FreeUnit | listed |
| `listen unix:...` | | listed |
| `server_name` | nothing: with one server block nginx serves every host | note |
| `set_real_ip_from` + `real_ip_header` (+ `real_ip_recursive`) | listener `forwarded`: `source`, `client_ip`, `recursive` | written |
| a second `server` block | convert it with `--server N` | listed |

### Locations and routes

| nginx | FreeUnit | |
|---|---|---|
| `location = /x` | `"uri": "/x"` | written |
| `location /p/`, `location ^~ /p/` | `"uri": "/p/*"` | written |
| `location ~ re` | `"uri": "~re"` | written |
| `location ~* re` | `"uri": "~(?i)re"` | written |
| `deny all;` | step with `"return": 404` (the decided default; `--deny-status 403` keeps the nginx status), in the deny list | written + note |
| `return 4xx;` | step with that `return`, in the deny list | written |
| `return 301 URL;`, `return 204;` | `{"return": 301, "location": "URL"}` | written |
| `return` with a body or with `$variables` in the URL | | listed, location skipped |
| `allow`/`deny` with addresses | the location is denied for every client | listed |
| `add_header` | `response_headers` (server headers are copied to steps without their own, as nginx inherits them) | written + note |
| `add_header` with `$variables`, `Content-Length`, `Transfer-Encoding` | | listed |
| `expires 30d` / `-1` / `max` / `epoch` | `Cache-Control` (and a fixed `Expires` for `max` and `epoch`) | written + note |
| a location with no handler | `share` without fallback (nginx serves the file or 404) | written + note |
| `alias`, `proxy_pass`, `internal`, nested locations | | listed, location skipped |

**Route order.** FreeUnit takes the first route step that matches. The
converter writes:

1. the **deny list**: every `deny all;` and `return 4xx;` location, in one
   step per status (as the Drupal recipe does);
2. `=` exact locations;
3. `^~` prefix locations, longest first;
4. regex locations, in file order;
5. plain prefix locations, longest first;
6. `location /` (or, without it, a plain `share` step).

Neighbouring steps with the same action are merged into one step. A note prints
the order and the source lines of each step. Two known differences from
nginx are printed as notes: the deny list wins over `=` and `^~`
locations, and a plain prefix that is longer than a `^~` prefix.

### Front controller and PHP

| nginx | FreeUnit | |
|---|---|---|
| `root /app/web;` | `"share": "/app/web$uri"`, PHP `"root": "/app/web/"` | written |
| `try_files $uri /index.php?$query_string;` (also `?$args`) | `share` with `"fallback": {"pass": "applications/NAME/index"}`; target `index` has `"script": "index.php"` | written |
| `try_files $uri @rewrite;` + `location @rewrite { rewrite ^ /index.php; }` | the same fallback | written + note |
| `try_files $uri =404;` | `share` without fallback | written |
| `try_files $uri $uri/ ...` | the `$uri/` part is not equal | written + listed |
| other `try_files` forms, `?q=$uri` | | listed |
| `index ...` | FreeUnit uses its own `index` options; not equal | listed |
| location with `fastcgi_pass` | step with `"pass": "applications/NAME/direct"` | written |
| `fastcgi_split_path_info`, `fastcgi_index index.php`, `try_files $fastcgi_script_name =404` in the PHP location | nothing needed | note |
| `fastcgi_param` of the standard CGI set (`SCRIPT_FILENAME`, `HTTPS`, ...) | FreeUnit sets `$_SERVER` itself | listed |
| `fastcgi_param` with `$variables` | | listed |
| `fastcgi_param NAME literal` | application `environment` | written + listed (not in `$_SERVER`) |
| `fastcgi_read_timeout`, `request_terminate_timeout` | `"limits": {"timeout": N}`; two different values are listed, not written | written + note |

### php-fpm pool

| php-fpm | FreeUnit | |
|---|---|---|
| `pm = static`, `pm.max_children = N` | `"processes": N` | written |
| `pm = dynamic`, `pm.max_children`, `pm.min_spare_servers` | `"processes": {"max": M, "spare": S}` | written + note |
| `pm = ondemand`, `pm.process_idle_timeout` | `"processes": {"max": M, "spare": 0, "idle_timeout": T}` | written |
| `pm.max_requests` | `"limits": {"requests": N}` | written |
| `php_admin_value[k]`, `php_value[k]` | `"options": {"admin": {...}}`, `{"user": {...}}`, string values | written |
| `php_admin_flag[k]`, `php_flag[k]` | `"1"` or `"0"` | written + note |
| `opcache.memory_consumption`, `opcache.jit_buffer_size`, `opcache.preload` | put them in `php.ini` (`--php-ini`) | listed |
| `extension`, `zend_extension`, `disable_functions`, `disable_classes` | | listed |
| `env[NAME] = value` | `environment` | written |
| `env[NAME] = $VAR`, `clear_env` | | listed |
| `chdir` | `working_directory` | written + note |
| `user`, `group` | need a root `unitd` | listed |
| `[global]` options, other pools | | listed |

### settings.http and logs

| nginx | `settings.http` | |
|---|---|---|
| `client_max_body_size 8m` | `max_body_size` (bytes) | written |
| `client_max_body_size 0` | | listed |
| `client_header_timeout`, `client_body_timeout`, `send_timeout` | `header_read_timeout`, `body_read_timeout`, `send_timeout` | written |
| `keepalive_timeout T [H]` | `idle_timeout` T; H is listed | written |
| `large_client_header_buffers N S` | `large_header_buffers`, `large_header_buffer_size` | written |
| `client_body_buffer_size`, `client_body_temp_path` | `body_buffer_size`, `body_temp_path` | written |
| `server_tokens off` | `server_version: false` | written |
| `gzip off` / `gzip on` | off is the default / `compression` is written by hand | note / listed |
| `access_log PATH [combined]` | top-level `access_log` | written + note |
| `access_log off` (server) | nothing, off is the default | note |
| `access_log` with another format, or per location | | listed |
| the same setting inside a `location` | `settings.http` is global | listed |

## Profile drupal

Without a profile, the converter writes only what the nginx file has.
With `--profile drupal` (option `profile: 'drupal'`), it also adds the
route rules of the FreeUnit Drupal how-to (`howto/drupal.rst`, the
"routes" of its configuration). The lists are in `src/profiles.js`. Each
change of the profile is a note.

| Step | What the profile writes |
|---|---|
| 0 | The recipe deny list, `"return": 404`: 32 globs from `"!*/.well-known/*"` to `"*~"`. |
| next | The deny steps from nginx, as without a profile. A pattern that is also in the recipe list is written once (in step 0) when nginx also answers 404. When nginx answers with another status (`--deny-status 403`, `return 410`), step 0 leaves the pattern out and the nginx step keeps its status. Both cases get a note. nginx regex denies are kept. They stay in their own steps: in one shared step, the recipe's `"!*/.well-known/*"` would also apply to them. |
| next | The PHP entry points, passed to the `direct` target. This list replaces the patterns of the nginx PHP locations (`fastcgi_pass`). |
| next | `["!/index.php", "!/index.php/*", "*.php"]`, `"return": 404`: every other `.php` URI. |
| then | The steps from the nginx locations, in the order above, and the `share` last. |

The PHP entry points are the list of the how-to:

```
/core/authorize.php       /core/core.api.php      /core/globals.api.php
/core/install.php         /core/modules/statistics/statistics.php
~^/core/modules/system/tests/https?\.php           /core/rebuild.php
/index.php   /index.php/*   /update.php   /update.php/*
```

The `drupal.json` of the DDEV add-on leaves out `/core/authorize.php`,
`/core/core.api.php`, `/core/globals.api.php` and
`/core/modules/statistics/statistics.php`. The profile has them.

- **Front controller.** The `share` and its fallback to `index.php` stay as
  converted from nginx. If nginx has no front controller, the profile adds
  `"fallback": {"pass": "applications/NAME/index"}` to the last `share`.
- **No PHP location.** If no nginx location has `fastcgi_pass`, the profile
  still adds the PHP steps and the `direct` target.
- **Case.** As the recipe says, its patterns match case-sensitively:
  `*.yml` does not deny `.YML`, `*.php` does not match `.PHP`, and
  `*/Root` does not deny `*/ROOT`. nginx regex denies with `~*` (written as
  `~(?i)`) still cover case variants of what they match. Keep the document
  root on a case-sensitive file system.
- **Status.** The profile steps answer 404. `--deny-status` changes the
  steps from `deny all;`. If nginx denies a recipe pattern with another
  status, that pattern leaves step 0 and keeps the nginx status.
- **Order.** The PHP steps come before the steps from nginx locations, as
  in the recipe, so no `.php` URI reaches a `share`. In nginx, an exact or
  `^~` location could take a `.php` URI first.

Checked with a FreeUnit build with the PHP module: the bench and DDEV
pairs with `--profile drupal` answer 200 to the PUT. The listed entry
points run (`/core/authorize.php` too), `/index.php/node/1` gets PATH_INFO
`/node/1`, and `/other.php`, `/sites/default/settings.php`,
`/vendor/autoload.php` and `/core/composer.json` answer 404.

## What is not converted

These always go into the not-converted list with their line:

- nginx: `rewrite` (except the plain front controller above), `if`, `map`,
  `set`, `auth_basic*`, `limit_req*`, `limit_conn*`, `error_page`,
  `internal`, X-Accel headers (`X-Accel-Redirect`, ...), `fastcgi_cache*`,
  `proxy_cache*`, FastCGI buffer tuning (`fastcgi_buffers`,
  `fastcgi_buffer_size`, ...), `fastcgi_intercept_errors`,
  `fastcgi_send_timeout`, `fastcgi_connect_timeout`, `include` (the tool
  does not read other files), `ssl_*`, `http2`, `http3`, `sendfile`,
  `open_file_cache*`, `log_format`, `log_not_found`, per-location
  `access_log off`, `fastcgi_param` with nginx variables, `error_log` and
  `worker_processes` (start options of `unitd`, not config), and every
  directive the converter does not know.
- php-fpm: `listen*`, `pm.status_path`, `pm.status_listen`, `ping.*`
  (use `GET /status`), `slowlog`, `request_slowlog_timeout`,
  `security.limit_extensions` (the route steps do this job), `chroot`,
  `rlimit_*`, `catch_workers_output`, `pm.start_servers`,
  `pm.max_spare_servers`, `include`, and every key it does not know.

`test/not-converted.test.mjs` checks each of these with a real input file.

## Validate with a real unitd

There is no offline check: FreeUnit validates a config when you PUT it to
the control socket. `scripts/validate.sh` does that and prints FreeUnit's
error with the JSON path from `location.path`, and the value at that path:

```console
$ scripts/validate.sh --test-ports 18080 config.json
HTTP 400
error:   Invalid configuration.
detail:  The "spare" number must be less than or equal to "max".
path:    /applications/drupal/processes/spare
value:   3
$ echo $?
4
```

Exit codes: 0 = 200 (applied), 1 = usage or no socket, 4 = 400 (refused),
5 = 500 or other (valid, but it did not apply: for example a missing
document root or a port in use).

`--test-ports BASE` moves the listeners to `127.0.0.1:BASE`, `BASE+1`, ...
so an unprivileged `unitd` can bind them. `--test-log` moves `access_log`
to a temporary file. `--socket PATH` names the control socket (default:
`$UNIT_SOCKET`, or the one of `scripts/run-unitd.sh`).

A PUT **replaces** the config of that `unitd`. Use a throwaway one.

### A throwaway unitd built from source

```console
$ scripts/build-unitd.sh PATH/TO/freeunit        # copies the tree to scratch/build
$ scripts/run-unitd.sh start scratch/build/build/sbin/unitd scratch/build/build/lib/unit/modules
$ scripts/validate-fixtures.sh                    # every fixture pair, and bench + DDEV with --profile drupal
$ scripts/run-unitd.sh stop
```

`build-unitd.sh` builds the PHP module when `php-config` and the PHP embed
library are installed (on Debian and Ubuntu: `php-dev` and
`libphpX.Y-embed`). Without the PHP module, every converted config answers
400 at `/applications/NAME/type`: `The module to run "php" is not found
among the available application modules.`

`run-unitd.sh` starts `unitd` inside `scratch/run/` with the relative
socket path `c.sock`. An absolute socket path longer than about 100 bytes
fails with `bind(...) failed (22: Invalid argument)`.

In a freeunit-exp checkout, `PATH/TO/freeunit` can be `../..`: the copy
leaves out `tools/migrate/scratch`. CI does the same steps in
`.github/workflows/migrate-tools.yml` on each pull request that changes
`tools/migrate/` or the config validator.

`validate-fixtures.sh` puts a small `index.php` in `scratch/www`. Without
it, an application with `"script"` does not start: the PUT answers 500,
and the `unitd` log says `script realpath(...) failed`.

### In a FreeUnit PHP image

The images have `curl` and the PHP module. The socket is
`/var/run/control.unit.sock`. Create the document root of your config in
the container first, or the PUT answers 500:

```console
$ docker run -d --name fu-check ghcr.io/freeunitorg/freeunit:latest-php-8.4
$ docker exec fu-check mkdir -p /var/www/site/web
$ docker cp config.json fu-check:/srv/check.json
$ docker exec fu-check curl -sS -X PUT --data-binary @/srv/check.json \
      --unix-socket /var/run/control.unit.sock http://localhost/config
$ docker rm -f fu-check
```

(Not run while writing this README; the image tag and socket path are from
the FreeUnit repository.)

### What a 200 does not prove

A 200 means FreeUnit bound the listeners and started the application. It
does not prove that the routes do what nginx did. With `"spare": 0`
(`pm = ondemand`) PHP starts at the first request, so a wrong
`working_directory` shows only then, as 503. Request a few URLs after the
PUT: a static file, a page, and the deny-list URLs (for Drupal:
`/sites/default/settings.php`, `/.git/config`, `/core/composer.json`).

## Known limits of v0

- One server block, one pool. `include` files are not read.
- Directives in `http { }` outside the server block are listed; they are
  not applied to the server.
- Regexes are copied as they are. FreeUnit checks them when the config is
  PUT (an invalid one answers 400 with its path). nginx and FreeUnit may
  normalise the URI in different ways before matching; this was not
  compared.
- `--test-ports` maps `[::]:80` to an IPv4 test port, so an IPv6 bind
  problem does not show in the check.
- Without a profile, the converter writes the route order for nginx
  semantics as described above. It does not add rules that the nginx file
  does not have, such as the Drupal recipe's allow-list of PHP entry
  points. Use `--profile drupal` for those, or compare the output with the
  Drupal how-to of FreeUnit before you use it.
- One profile: `drupal`. Its lists are a copy of the how-to; when the
  how-to changes, change `src/profiles.js` and `test/profile.test.mjs`.

## Tests

```console
$ npm test          # or: node --test test/*.test.mjs (not bare "node --test")
```

- `test/golden.test.mjs`: one golden test per fixture pair. The bench pair
  must equal the project's `freeunit.json` after the documented
  differences in `test/golden/bench-differences.mjs`. The other pairs are
  compared with `test/golden/*.json`; after an intended change, run
  `UPDATE_GOLDEN=1 npm test` and review the diff.
- `test/rules.test.mjs`: one test per mapping rule, each on a real input
  file.
- `test/profile.test.mjs`: the "drupal" profile (entry points, deny list
  first, written-once patterns, notes). `test/golden/bench-drupal.json`
  and `ddev-drupal.json` hold the profile output for the two public pairs.
- `test/not-converted.test.mjs`: every item of the not-converted list,
  by the marked lines of `test/fixtures/own/not-converted*.conf`.
- `test/parser.test.mjs`, `test/cli.test.mjs`, `test/web.test.mjs`.

## Fixtures and their licences

| Folder | From | Licence |
|---|---|---|
| `test/fixtures/bench/` | freeunitorg/benchmarks-drupal at `d2851a3`: `nginx.conf`, `php-fpm.conf`, `freeunit.json` | Apache-2.0, `LICENSE` copied next to the files |
| `test/fixtures/ddev/` | ddev/ddev at `38f8325`: `nginx-site-drupal11.conf` (one template value filled in), php 8.4 `www.conf` | Apache-2.0, `LICENSE` copied next to the files |
| `test/fixtures/own/` | written for these tests | Apache-2.0 (this project) |

Each folder has a `SOURCE.md` with the exact URLs and the changes made.
Neither upstream repository has a NOTICE file at those commits.

Not used:

- Wodby `drupal11.conf.tmpl` (MIT): a gomplate template with many template
  tags; it must be rendered before it is an nginx file. Left for later.
- Skilld `unit.json` (MIT): an NGINX Unit config, input for a different
  tool (Unit to FreeUnit check), not for this converter.
- drupal.org and nginx.org recipe pages: their licence is not clear for an
  Apache-2.0 fixture, so they are not copied. Note: the first line of the
  bench `nginx.conf` says part of it comes from "Drupal's nginx recipe".

## Licence

Apache License 2.0, see `LICENSE`.
