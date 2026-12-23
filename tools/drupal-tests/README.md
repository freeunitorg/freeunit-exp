# Faster Drupal tests with a warm process

Two tools for PHPUnit 12.5 and Drupal 12. No file of core or vendor is changed.

- `forkrunner/`: core runs each kernel and functional test in a new PHP process.
  Here one warm process, with the classes loaded and OPcache on, forks a child for
  each test. It is what FreeUnit's prototype process does for applications.
- `snapshot/`: installs a test site once for each set of installation parameters
  and copies the SQLite file and the site directory for the other tests.

```sh
cd web
php /path/to/forkrunner/phpunit.php -c core core/modules/node/tests/src/Kernel

DRUPAL_TEST_SNAPSHOT=$(mktemp -d) FORKRUNNER_INI=apc.enable_cli=1 \
    php /path/to/forkrunner/phpunit.php -c core \
    --bootstrap /path/to/snapshot/bootstrap.php \
    core/modules/node/tests/src/Functional
```

## Measured

SQLite on tmpfs, one job, a 4-core cloud machine:

| Tests | PHPUnit | with the tools |
| --- | --- | --- |
| 23 kernel tests, median of 3 | 19.0 s | 10.1 s |
| 728 kernel tests, one run | 353 s | 140 s |
| 34 functional tests, median of 3 | 86.9 s | 33.6 s |
| 132 functional tests, one run | 322 s | 188 s |

Pass and fail were the same for each test, tests that must fail included, except
ten tests of `ApcuBackendTest`, which need `apc.enable_cli=1` and fail without it
in plain PHPUnit too.

Unit tests gain nothing. Serving the test site from the PHP worker mode of FreeUnit
gains 4 to 11 % and broke one test, so it is not here: a functional test makes only
12 to 18 requests and spends its time on the installation.

## Limits

- SQLite only for the snapshot. Use a new directory for each run: its key does not
  see changed code. The tests share the site UUID, the hash salt and the cron key.
- A PHPUnit process with one class, as `run-tests.sh` starts it, gains less, and a
  class with one method gets slower.
- `forkrunner` replaces a class that PHPUnit marks as internal. Another version of
  PHPUnit needs a check.
- Not tried: parallel runs, MySQL, contributed modules, the whole suite of core.

`test/labdbg` is a module with tests that fail, throw, hit a fatal error, exit or
get killed. `test/same.py A.xml B.xml` compares two JUnit logs test by test.
