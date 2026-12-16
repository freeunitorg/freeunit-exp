# Source of these fixtures

From the FreeUnit project's own benchmark repository, at commit
d2851a3dd93a97a28e367c48e41455173249f850:

- `nginx.conf`: https://github.com/freeunitorg/benchmarks-drupal/blob/d2851a3dd93a97a28e367c48e41455173249f850/docker/runtimes/nginx.conf
- `php-fpm.conf`: https://github.com/freeunitorg/benchmarks-drupal/blob/d2851a3dd93a97a28e367c48e41455173249f850/docker/runtimes/php-fpm.conf
- `freeunit.json`: https://github.com/freeunitorg/benchmarks-drupal/blob/d2851a3dd93a97a28e367c48e41455173249f850/docker/runtimes/freeunit.json

Licence: Apache License 2.0 (`LICENSE` in this folder is the copy from that
repository). The repository has no NOTICE file at that commit.

The files are copied without changes.

Open point: the first comment line of `nginx.conf` says its rewrite and
fastcgi block comes from "Drupal's nginx recipe". The licence of that recipe
was not checked.
