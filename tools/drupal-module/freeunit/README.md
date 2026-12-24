# FreeUnit module for Drupal

Shows how the FreeUnit server under a Drupal site is doing. It reads and never
changes the server. Drupal 12 and PHP 8.5 are needed.

What it adds:

- the page "Reports > FreeUnit" (`/admin/reports/freeunit`);
- four blocks with the same panels: "FreeUnit server", "Scheduled runs",
  "FreeUnit release" and "FreeUnit city". They fit a block region or the
  contributed
  [Dashboard](https://www.drupal.org/project/dashboard) module;
- the command `vendor/bin/dr freeunit:collect`, which fetches the data;
- a line on the status report. It warns when nothing was collected, when the
  last fetch failed, when the numbers are older than 15 minutes, and when an
  application had no idle process;
- the permission "view freeunit status", for all of the above except the status
  report.

A page view never asks the server or the network. It shows what the last
`freeunit:collect` stored. If a fetch fails, the last good numbers stay, with
their time and the error.

## Setup

Copy this folder to `web/modules/freeunit`, enable the module, and add the
sources to `settings.php`. Each of them is optional.

```php
// The status socket of FreeUnit 1.38 (still a draft, freeunit#1167) ...
$settings['freeunit_status'] = 'unix:/run/freeunit/status.sock';
// ... or a file with the answer to GET /status, for 1.37.
$settings['freeunit_status'] = '/run/freeunit/status.json';

// The public state of the FreeUnit project, for the release panel and the city.
$settings['freeunit_project'] = 'https://raw.githubusercontent.com/andypost/freeunit-model/state/state.json';
```

Run `vendor/bin/dr freeunit:collect` once a minute, from a scheduler or cron, as
the user of the site. It exits with 1 if a source failed.

**With a status socket**, start the server so that the site can read it:

```
unitd ... --status unix:/run/freeunit/status.sock --status-user www-data
```

**With a file**, root's cron writes it. The rename keeps a reader from seeing
half a file:

```
* * * * * curl -sf --unix-socket /run/control.unit.sock http://localhost/status -o /run/freeunit/status.new && mv /run/freeunit/status.new /run/freeunit/status.json
```

Do not give the site the control socket: whoever can write to it can run any
program as any user the server may use. The module refuses such a source and
says so.

## Scheduled runs

The panel reads the key-value collection `freeunit_jobs.runs`, which the
scheduler prototype in `tools/drupal-scheduler` (freeunit-exp#210) writes. It is
empty without that scheduler. A run without an end is "running" until its
timeout, and "killed" after it.

## The city

A street is a milestone, a house is an open issue or pull request, and a click
leads to it on GitHub. A dashed outline is a draft, a lit house is in review, a
low plot is an issue. The script adds the finished houses of the next release
and blinks a window now and then; it stays still for people who ask for reduced
motion. Without JavaScript the houses are there, without the finished ones.

## Not here

- Starting, stopping or configuring anything.
- History and charts. `/metrics` of the status socket is there for Prometheus.
- Response times, answers by class, memory: `/status` does not have them.

## Tests

```
cd web && SIMPLETEST_DB=sqlite://localhost//tmp/test.sqlite \
  ../vendor/bin/phpunit -c core/phpunit.xml.dist modules/freeunit
```

`drupal/core` from Packagist has no `core/tests` folder; take it from a clone of
Drupal of the same version.
