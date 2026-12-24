# Drupal jobs on FreeUnit

Cron, queues and Drush commands of a Drupal site, started by the server itself:
no crond, no supervisor, no visitor needed. A run starts from a warm PHP process, so
it costs tens of milliseconds, and its real result reaches the server.

**Experiment.** It needs two changes of FreeUnit that are not merged:

- [freeunit#452](https://github.com/freeunitorg/freeunit/pull/452): the top-level
  `schedules` option, an internal request at an interval;
- [freeunit#1178](https://github.com/freeunitorg/freeunit/pull/1178): the worker mode
  of PHP (stacked on [#1050](https://github.com/freeunitorg/freeunit/pull/1050)).

## How it works

`jobs.php` is an application in worker mode. It keeps the autoloader and the classes
of Drupal and Symfony in memory, but no booted site. For a request to `/cron` it
forks. The fork runs the command that the configuration gives for `cron`, in Drupal's
own console application, and ends. The parent waits for it and answers:

| Status | Meaning |
|---|---|
| 200 | done, or skipped because another server has it |
| 404 | no such job |
| 500 | the command failed or its process died |
| 504 | killed at the time limit, with every process it started in its group |

Each failure and each skipped run also gets a line in the log of the server. A
command cannot leave anything behind for the next one: its process is gone.

A schedule never starts a run while the last one is still going. The command comes only from the
configuration, and a request can only name it. The application needs no listener;
do not give it one that is open to others.

## Set up

Drupal 12, PHP 8.5 with `pcntl` and `posix`. Drush 15 adds its commands to the same
console application, `vendor/bin/dr`; without Drush the commands of core work.

1. Build FreeUnit from both branches:

   ```bash
   git checkout -b jobs 6673e46417e4df012a0658983284f97a2ca3bc29   # head of #1178
   git merge e4ed280182dacddc55bc8aa06607e2223fad26c7               # head of #452
   ```

   Three files conflict. Keep ours in `CHANGES` and `docs/changes.xml`. In the list of
   `src/test/nxt_tests.c` keep ours and add `nxt_router_schedule_test,`.

2. Copy `jobs.php` and `JobApplication.php` to a directory outside the web root.
3. Take the parts `applications.jobs` and `schedules` of [unit.json](unit.json).
4. Uninstall the module `automated_cron`, or cron also runs at the end of visits.

`JOBS` is a JSON object. Each job has:

- `command`: a list of strings, as after `dr` in a shell;
- `timeout`: seconds, 240 by default. Give the schedule a longer one, so that the
  answer still arrives;
- `once_per`: seconds, optional. Servers that share a database run the job once in
  each interval of this length. Use the interval of the schedule. The server that comes first
  takes the interval; if its run fails, the next interval is the next try.

The job `queue` of the example runs each minute for up to 50 seconds and may take longer to
finish its last item. The next run is then skipped, with a warning in the log, and the one after it goes
on. That is expected.

`disable_functions` must be exactly as in the example, or the application does not
start: in a fork these functions would answer the request in the name of the parent.
Set `JOBS_HOST` if visitors can see the records of the runs: they hold the host name otherwise.
Run `restart` for the application after each change of the code of the site.

## See the runs

The server counts them in `/status/schedules`. The site keeps the last 20 runs of each job
in its database, for a page or a script to read:

```php
\Drupal::keyValue('freeunit_jobs.runs')->getAll();
```

The fields are described at `JobApplication::started()`. A run that is over
its time limit and has no end was killed.

## Measured

Drupal 12.0.1 (standard, almost empty), Drush 15.0.0-rc1, PHP 8.5.4, MariaDB, one cloud
machine with 4 cores. Median of 20 requests after three to warm up, 12 for the shell. Other work may have
run on the machine, so read them as sizes, not as a benchmark.

| | `dr` in a shell | a job |
|---|---|---|
| `system:cron` | 130 ms | 23 ms |
| `queue:list` | 72 ms | 9 ms |

SQLite gives the same: 22 and 11 ms. The first run after a start took about 220 ms. The shell runs without OPcache, as PHP does by default. Drupal's requests to
drupal.org (updates, announcements) were off.

## Tests

[test/run.py](test/run.py) changes the site it gets, so use one made for it:

```bash
python3 test/run.py /usr/sbin/unitd /srv/site/web /srv/new-empty-dir www-data
```

25 checks in about 40 s: results and log lines of good, failing, dying and hanging
commands, the records, 300 runs for memory and leftover processes, a restart of the application and a stop
of the server during a run, two servers on one database.

All pass on MariaDB and on SQLite, on Ubuntu 26.04 (glibc) and on Alpine 3.25 (musl, PHP 8.5.14, SQLite).

With contributed modules, on SQLite: cron indexed 200 nodes with Search API 1.44.0, and the
command `advancedqueue:queue:process` of Advanced Queue 1.8.0 ran, with an empty queue. Pathauto 1.16.0,
Redirect 1.14.0 and Metatag 2.2.8 were installed too.

Not checked: PostgreSQL, thread-safe PHP, jobs longer than a few seconds, more than
one process for the jobs.

## SQLite and long jobs

SQLite lets one process write at a time. Pages from the page cache do not notice a job. A
page that is not in the cache yet writes to it, so it waits for a job that writes without
a pause. Three clients, four PHP processes:

| Page views, median / slowest | no job | cron again and again | a job that saves nodes without a pause |
|---|---|---|---|
| cached | 3.4 / 9 ms | 3.6 / 12 ms | 3.3 / 11 ms |
| first view | 17 / 51 ms | 18 / 348 ms | 97 / 2552 ms |

No request failed. For heavy jobs on SQLite use small portions, for example
`queue:run --time-limit`, or another database.

## Known problems

- A stop of the server during a run: the run ends as it should, but its parent may then
  end with signal 11 instead of a clean exit. The fix is
  [freeunit#1217](https://github.com/freeunitorg/freeunit/pull/1217).
- An application that cannot start is started again without a pause until
  [freeunit#919](https://github.com/freeunitorg/freeunit/pull/919) is merged. Look at
  the log after the first start.
