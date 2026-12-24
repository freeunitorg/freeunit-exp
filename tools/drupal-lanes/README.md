# Drupal lanes

Several versions of one Drupal site, side by side, on one FreeUnit. No
Docker and no root.

A *lane* is a git worktree with its own branch, PHP version, database, files
directory and address. A lane can come from another lane. Then `lanes`
copies the database of the parent and updates the copy, so the upgrade from
Drupal 9 to 10, 11 and 12 is a chain of steps, each of which can be repeated.
All the versions stay up at the same time.

This is an experiment. See [What is tested](#what-is-tested).

## Install

You need git, Composer, FreeUnit and one PHP module of FreeUnit for each PHP
version. On macOS:

```console
$ brew tap freeunitorg/unit https://github.com/freeunitorg/homebrew-unit
$ brew install composer freeunitorg/unit/unit
$ brew install freeunitorg/unit/unit-php@8.3 freeunitorg/unit/unit-php@8.5
```

Put `lanes` into a directory in your `PATH`.

## Use

Make a directory for the lanes, with a `lanes.json` in it. Start with
[example/](example/), which goes from Drupal 9 to 12.

```console
$ lanes init git@example.com:me/site.git
$ lanes add d9                  # the worktree, Composer, settings
$ lanes up                      # FreeUnit, http://d9.demo.localhost:8080/
```

Now put your content into the lane `d9`: with SQLite it is the file
`.lanes/db/d9.sqlite`, with MySQL or MariaDB the database `lanes_demo_d9`.
Copy the files into `d9/web/sites/default/files`. For a new site, run
`lanes drush d9 site:install` instead.

```console
$ lanes chain d10               # every lane from d10 on: code and database
$ lanes reload                  # FreeUnit serves the new lanes too
$ lanes compare                 # the same pages from every lane
```

`compare` prints a table and writes a report with the lost and new texts of
each page to `http://demo.localhost:8080/`. It ends with an error if a status
code or a number of entities differs. Changed texts are for you to judge.

| Command | What it does |
| --- | --- |
| `lanes migrate d11` | Repeats one step: a new copy of the database of `d10`, then the update |
| `lanes drush d11 ...` | Runs Drush with the code, PHP and database of the lane; `dr` since Drupal 12 |
| `lanes composer d11 ...` | Runs Composer with the PHP of the lane |
| `lanes status` | Addresses and versions; tells which lane has to be migrated again |
| `lanes doctor` | Checks the tools and the PHP modules |
| `lanes down` | Stops FreeUnit |

## A migration step

1. The database and the files directory of the parent are copied over those
   of the lane. The parent does not change. **Anything you changed in the
   database of the lane is lost**: keep changes in configuration, in code or
   in `prepare`.
2. `prepare` runs with the *old* code on the *new* database. This is the
   place to uninstall what the next version does not have.
3. The enabled extensions are compared with the new code. If one is missing,
   the step stops and names it.
4. `updatedb` and `cache:rebuild` run with the new code.

## lanes.json

| Key | Meaning |
| --- | --- |
| `name` | A part of the address: `LANE.NAME.localhost` |
| `port` | The port of FreeUnit, 8080 by default |
| `db` | `sqlite` (default) or `mysql`, also for MariaDB |
| `mysql` | `username`, `password`, `host` (`127.0.0.1`), `port`, `unix_socket`; the user may create databases |
| `docroot` | `web` by default |
| `php` | Paths of PHP, if they are not found: `{"8.5": "/path/to/php"}` |
| `unitd` | The path of `unitd`, if it is not in `PATH` |
| `compare` | The pages to compare; without it, up to 25 pages linked from the front page |

For each lane:

| Key | Meaning |
| --- | --- |
| `php` | The PHP version, such as `8.5` |
| `from` | The parent lane |
| `core` | The Composer constraint of Drupal core |
| `require`, `remove` | Packages to add, change or remove |
| `allow-plugins` | Composer plugins to allow |
| `prepare` | Drush commands as lists, or PHP scripts as strings |
| `branch`, `base` | The branch of the lane (`lane/NAME`) and where it starts |
| `ini`, `ini_file` | `php.ini` values, or a file |

`lanes add` commits `composer.json` and `composer.lock` to the branch of the
lane, because the next lane starts from it. It commits nothing else and never
pushes.

## What an upgrade to Drupal 12 runs into

Found with a site of the Standard profile, December 2026:

- **Drupal 12 has no Olivero and no Claro**, and no Search, Contact, History,
  Shortcut, Toolbar and Text with summary modules. Without the packages from
  drupal.org the updated site has no theme, and the `body` field has no code.
- **Drush 15 is not a command any more.** It adds its commands to `dr`, the
  command line of Drupal core.
- `dr` says `Command "updatedb" is not defined` when it cannot start Drupal, for
  example without a database. It does not tell the reason. `lanes` checks the
  connection first.
- Drush 15.0.0-rc1 needs `chi-teck/drupal-code-generator` `^4@dev` in your
  `composer.json`. Otherwise Composer finds no solution for Symfony 8.
- Drupal 11.5 needs `symfony/runtime` in `allow-plugins`.
- Drupal 9.5 also runs on PHP 8.3, so PHP 8.3 and 8.5 are enough for all four
  versions.

## What is tested

`tests/run.sh DIR` creates a Drupal 9 site and runs the whole chain, the
comparison and a step that has to fail. `DB=mysql` runs it on MariaDB.

- Linux x86-64, glibc: SQLite and MariaDB 10.11, FreeUnit 1.37.3 with PHP 8.1,
  8.3 and 8.5 loaded at the same time.
- macOS: not tested yet. Run `tests/run.sh DIR` on a Mac, or start the workflow
  `drupal-lanes.yml` by hand (SQLite only).
- Not tested: PostgreSQL (not supported), multisite, a site with many contrib
  modules, Safari with `*.localhost` addresses.

On Alpine, FreeUnit 1.37.3 has a bug with two PHP modules at the same time.
It is fixed in master
([#1039](https://github.com/freeunitorg/freeunit/pull/1039)).
