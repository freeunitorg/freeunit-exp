# Worker builder for PHP applications

FreeUnit's PHP worker mode starts an application once and serves many requests
with it. Each framework needs its own worker script, and each script needs the
same care: put back what a request has changed, end a process that has grown,
show changed code during development. This package holds that care once, and
`fu-worker` writes the few lines that differ.

**State: experiment.** It needs the worker mode of
[freeunit#1050](https://github.com/freeunitorg/freeunit/pull/1050), with
`unit_reset_statics()` of
[freeunit#1178](https://github.com/freeunitorg/freeunit/pull/1178) for old code,
and PHP 8.2. Without
[freeunit#1051](https://github.com/freeunitorg/freeunit/pull/1051) the last answer
of a process that is replaced can be lost: 44 of 76,800 answers of 30 KB were a
500, with it 0. The package is not on Packagist, and its name may change.

## Use

```shell
composer config repositories.php-worker path /path/to/tools/php-worker
composer require freeunit/php-worker:@dev
vendor/bin/fu-worker detect .          # the framework, and what is missing
vendor/bin/fu-worker init . --classic  # writes worker.php and unit.json
```

Load `unit.json` into FreeUnit. The worker listens on port 8080. With
`--classic` the same application runs without a worker on port 8081, so the two
can be compared:

```shell
vendor/bin/fu-worker check http://127.0.0.1:8081 http://127.0.0.1:8080 requests.txt
```

`requests.txt` has one request in each line, `/path` or `POST /path a=1&b=2`.
Two visitors send them in turn, twice. `check` prints each answer that differs in
status, headers or body, and exits with 1 then. It does not compare long tokens,
dates and the values of cookies; `--ignore=<regex>` adds more.

| Application | How it runs |
| --- | --- |
| Symfony 7.4 | the FrankenPHP runner of `symfony/runtime`, unchanged |
| Laravel with Octane | Octane's worker for FrankenPHP, unchanged |
| CodeIgniter 4.7 | the script of `spark worker:install`, unchanged |
| own code | `worker.php` calls your function for each request |
| Drupal | refused: it needs its own cleanup, see `tools/drupal-worker` in [#205](https://github.com/freeunitorg/freeunit-exp/pull/205) |
| WordPress | refused: use classic mode |

The unchanged workers find `frankenphp_handle_request()`, which this package
defines on top of `unit_handle_request()`. No file of a framework is changed.

## The parts

`worker.php` lists the parts, and it is yours to edit.

| Part | What it does |
| --- | --- |
| `Front` | names `index.php` in `$_SERVER`, as classic mode does |
| `Environment` | puts back ini settings, time zone, locale, umask, directory, environment, multibyte and libxml settings, error handlers, the seed of `mt_rand()` |
| `Statics` | puts back static properties and `static $x` variables |
| `Globals` | puts back global variables |
| `Limits` | collects cycles, ends a process above half of `memory_limit` |
| `Reload` | development only, with `FU_WORKER_DEV=1` in `environment`: an edit is in the next answer |
| `Audit` | test sites only: logs each state that one request leaves for the next |

`fu-worker init` uses `Statics` and `Globals` only for own code. Frameworks clean
up their own objects, and keep services in static properties on purpose.

A part of your own extends `FreeUnit\Worker\Part` and has up to three functions:
`boot()` after the start, `before()` in each request, `after()` between two.

## What to know

- "Put back" means the state after the start of the application. A service that
  sets an ini value once, when the first request creates it, loses the value
  after that request. Name such settings, and only them. For Symfony `init`
  writes `new Environment(keep: ['session.save_path'])`. `check` finds these
  cases.
- A static property with a type and no default value cannot be put back. The log
  names it once for each process.
- An object in a static property stays, with what a request changed inside it.
- `register_shutdown_function()` runs when the process ends, not after a request.
- `exit()` works and costs a new process.
- `Reload` answers with 307, so a client that does not follow redirects sees it.
  An edit of a file while the first request loads it can be missed; the next edit
  is not.
- After a deploy restart the application:
  `GET /control/applications/worker/restart`.

## What was checked

`test/server.py` ran on PHP 8.5 and 8.3 with OPcache, on a 4-core cloud machine,
with new projects of Symfony 7.4.27, Laravel 13.49 and CodeIgniter 4.7.7. Their
test routes change the time zone, ini settings, the locale and error handlers.

- `check`, 36 comparisons for each framework: sessions of two visitors, a form,
  a renamed session cookie, redirects, 404, 500, static files: 0 differences.
- Load, 3000 requests of 8 visitors, 4 processes, each replaced after 200
  requests: no failed request, no answer for the wrong visitor. The answers of
  the frameworks were small, under 1 KB.
- Memory of one process over 3000 requests: 4 KB of growth or less after the
  first 1000.
- Hot reload of code and templates: 10 edits in a row, each in the next answer.
- A worker without the parts, for the same small application: `check` refuses it
  and `Audit` names all eight places that leak.

Median time of the 36 requests, one client, PHP 8.5:

| | classic | worker | private memory of a process |
| --- | --- | --- | --- |
| Symfony | 2.8 ms | 1.2 ms | 7 MB |
| Laravel | 8.1 ms | 3.0 ms | 29 MB |
| CodeIgniter | 3.8 ms | 2.8 ms | 8 MB |

The gain is the start of the framework, so a heavy page gains less.

Not checked: databases, queues, uploads, streamed answers, thread-safe PHP,
PHP 8.2, Symfony 8, Yii, real applications with many packages.

## Tests

```shell
php test/parts.php                  # the parts and init, no server needed
sh test/apps.sh /tmp/apps           # makes the three projects, needs Composer
UNITD=/path/to/unitd MODULES=/path/to/modules python3 test/server.py /tmp/apps
```
