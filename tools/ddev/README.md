# FreeUnit for DDEV

Run your Drupal site on [FreeUnit](https://freeunit.org) in
[DDEV](https://ddev.com). FreeUnit replaces nginx and php-fpm in the web
container and runs PHP itself. Drush, Composer, Xdebug, Mailpit and the
database work as before.

## Quick start: a new Drupal 12 site

Drupal 12 needs PHP 8.5; DDEV's `drupal12` project type sets it.

```bash
git clone --depth 1 https://github.com/freeunitorg/freeunit-exp ~/freeunit-exp

mkdir my-site && cd my-site
ddev config --project-type=drupal12 --docroot=web
ddev start
ddev composer create-project "drupal/recommended-project:^12"

ddev add-on get ~/freeunit-exp/tools/ddev
ddev restart        # the first restart builds FreeUnit, about a minute
ddev launch         # the Drupal installer, served by FreeUnit
```

To check that FreeUnit answers:

```bash
curl -sI https://my-site.ddev.site | grep -i '^server'
# server: Unit/1.37.3
```

For an existing site, run only the last three commands in its project
directory.

## Commands

| Command | What it does |
| --- | --- |
| `ddev freeunit reload` | Applies `.ddev/freeunit/drupal.json` without a restart; prints FreeUnit's error if the file is invalid |
| `ddev freeunit restart` | Starts new PHP processes (clears OPcache) |
| `ddev freeunit status` | Shows connections, requests and PHP processes |
| `ddev freeunit config` | Shows the configuration that runs |
| `ddev freeunit log` | Shows the last lines of the FreeUnit log (`ddev logs` has it too) |
| `ddev xdebug on` | Works as usual; DDEV restarts FreeUnit with Xdebug loaded |

## Settings

- **PHP version.** FreeUnit uses the project's PHP. For PHP 8.6 (NTS, needs
  DDEV v1.25.6 or later): `ddev config --php-version=8.6 && ddev restart`.
  The add-on builds FreeUnit again for the new version.
- **php.ini.** FreeUnit reads the same `php.ini` and `conf.d` as php-fpm
  would, so `.ddev/php/*.ini` works. Run `ddev restart` after a change.
- **Routes.** Edit `.ddev/freeunit/drupal.json`, then
  `ddev freeunit reload`. Remove its `#ddev-generated` line first, or the
  next `ddev add-on get` replaces your changes.
- **FreeUnit version.**
  `ddev dotenv set .ddev/.env.freeunit --freeunit-version=1.37.3`, then
  `ddev restart`.

## Switch back to nginx

```bash
ddev add-on remove freeunit
ddev restart
```

## Known limits

- The first `ddev restart`, and the first one after a PHP or DDEV upgrade,
  compiles FreeUnit in the web image. It needs access to github.com.
- FreeUnit runs as your user, as php-fpm does in DDEV. The `user`, `group`
  and `isolation` application options do not apply.
- The routes are written for Drupal 10 and later. Other applications need
  their own routes in `drupal.json`.
- DDEV publishes no direct host port for FreeUnit; use the project URL.
- `ddev add-on get` takes a local directory for now. A separate
  `freeunitorg/ddev-freeunit` repository would allow
  `ddev add-on get freeunitorg/ddev-freeunit` and the DDEV add-on registry.

## Tests

`tests/test.bats` follows the
[DDEV add-on template](https://github.com/ddev/ddev-addon-template). It
needs DDEV, Docker and bats:

```bash
cd tools/ddev && bats ./tests/test.bats
```
