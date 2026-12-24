# Drupal 12 in FreeUnit's PHP worker mode

One warm Drupal kernel serves many requests: `worker.php` boots Drupal once and
answers in a loop. After each request `Cleaner.php` puts back what classic PHP
throws away, so a page is the same as in classic mode.

**State: experiment.** It needs the PHP worker mode of
[freeunit#1050](https://github.com/freeunitorg/freeunit/pull/1050) with
`unit_reset_statics()`, PHP 8.5 and Drupal 12. No file of Drupal is changed.

## Use

1. Copy `worker.php`, `Cleaner.php`, `Reloader.php` and `StaticAudit.php` to a
   directory outside the web root, for example `/var/www/drupal-worker`.
2. Adapt the paths in `unit.json` and load it. It has two applications: the
   worker serves `index.php`, a classic one serves `update.php`,
   `core/install.php` and `core/rebuild.php`. The routes must not share the
   source of PHP files, `settings.php` above all.
3. After a deploy: `dr cache:rebuild`, then
   `GET /control/applications/drupal/restart`.

| Variable | Meaning |
| --- | --- |
| `DRUPAL_ROOT` | the `web` directory, required |
| `DRUPAL_WORKER_RELOAD` | `custom` or `all`: changed code shows at once, development only |
| `DRUPAL_WORKER_DEBUG` | `1` adds `X-Drupal-Worker: pid:request:MB` |
| `STATIC_AUDIT` | log file: every static or global that changed between requests |

Do not use Symfony's own `FrankenPhpWorkerRunner` for Drupal 12, with or without
`FRANKENPHP_RESET_KERNEL`: it does not reset a `DrupalKernel`, so the page cache
returns the first page for other URLs.

## What it gains

Median, one client, Umami on SQLite, a 4-core cloud machine, 3 runs each:

| Page | classic | worker |
| --- | --- | --- |
| cached, anonymous | 3.2 ms | 2.6 ms |
| cached, anonymous, on MariaDB | 2.5 ms | 1.5 ms |
| node, signed in | 21 to 23 ms | 17 to 22 ms |
| `/admin/content` | 121 to 143 ms | 130 to 131 ms |

The gain is the bootstrap. Heavy pages do not get faster.

## Database connections

`Cleaner` closes them after each request, as PHP does in classic mode. A connection
that stays open gives the next visitor what the last one left on it: a transaction
that code started past the API of Drupal, `SET`, `GET_LOCK()`, temporary tables.
After such a `BEGIN` the later requests write into a transaction that is never
committed, and its locks block other processes.

The price of a new connection is about 0.4 ms on a local MariaDB and 1.2 ms on
SQLite, which also writes back and deletes its log when the last connection
closes. On MariaDB `PDO::ATTR_PERSISTENT` in `settings.php` works too, and the
same test passes with it; it saves about 0.1 ms with a local server, more with a
remote one.

## What was checked

- `test/diff.py`: 308 comparisons of status, headers and bodies with classic mode
  (users, roles, forms, AJAX, uploads, languages, errors, cron, batch, module
  install from another process): 0 differences. Without `unit_reset_statics()`
  there are 8 in one round of 154.
- `test/load.py`: eight clients, four processes, caches rebuilt by another process
  meanwhile: no answer for the wrong user or page.
- `test/mem.py`: 1200 mixed requests in one process, 37 to 50 MB, no growth.
- `test/reload.py`: 0 wrong answers with one and with three processes.
- `test/database.py`: a raw `BEGIN`, `SET`, a lock and a temporary table do not reach
  the next request, on MariaDB and SQLite (the lock on MariaDB only).
- `test/cached_first.py`: a process whose first request is a cached page stays.
- `test/handoff.php`: what the reloader leaves for the next process; needs no Drupal.

Not checked: contributed modules, Redis or Memcache, PostgreSQL, thread-safe PHP.
On MariaDB only `database.py`, `cached_first.py`, a restart of the database and the
cost were tried.

## Changes by another process

`Cleaner::begin()` reads when the cached container was written (10 to 20 us on
SQLite, about 80 us on MariaDB). After a module install or a cache rebuild the
request gets a new kernel, and the process ends after it.

Changed PHP code is not noticed in production: restart the application.

## Hot reload

PHP cannot replace a class or a function that is loaded, and neither OPcache nor
JIT changes that. So a request that finds a changed PHP file is answered with 307
to the same URL and the process ends; the next one starts with a warm OPcache.
Templates and YAML are handled in place. From an edit to the right answer, in ms:

| Edit | median |
| --- | --- |
| nothing changed | 8 to 11 |
| body of a class or of a hook in `.module` | 20 to 27 |
| Twig template | 14 |
| `routing.yml` | 80 |
| `services.yml` | 120 |
| new hook method | 260 |

Only `modules`, `themes` and `profiles` without `contrib` and `tests` are watched
in the mode `custom`. Drupal's own file cache compares times in whole seconds, so
two edits of the same YAML file or hook class within one second can look like one,
as in classic mode.

## What contributed modules may break

- Static properties outside `Drupal\`: give the namespace to `Cleaner`.
- `register_shutdown_function()` called directly: it runs when the process ends.
- `drupal_register_shutdown_function()` called once for the process, for example
  at file level in a `.module` file: it runs after the first request only.
- Globals set at file level: `require_once` does not run again.
- `include_once` and function definitions in `settings.php`, which is read again
  for each request.
- `putenv()` stays.
- `exit()` works, but costs a new process.

Run a test site with `STATIC_AUDIT` to find such code.

## Bugs of Drupal core that worker mode shows

- `Renderer::$contextCollection` keeps every request object (about 6 MB for a
  node form).
- `FormState::$anyErrors`: after one failed form, later forms are ignored.
- `Container::get()` catches `\Exception`, not `\Throwable`: after a `TypeError`
  in a constructor the service is "circular" for ever.
- `static` variables in `views` (`InputRequired`, `RssFields`) and `default_admin`.

`Cleaner` works around all of them.
