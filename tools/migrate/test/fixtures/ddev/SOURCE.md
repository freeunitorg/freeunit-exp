# Source of these fixtures

From DDEV (https://github.com/ddev/ddev), at commit
38f83256a20954e870e40d3865f96a7f72ca3465:

- `nginx-site-drupal11.conf`: https://github.com/ddev/ddev/blob/38f83256a20954e870e40d3865f96a7f72ca3465/pkg/ddevapp/webserver_config_assets/nginx-site-drupal11.conf
- `www.conf`: https://github.com/ddev/ddev/blob/38f83256a20954e870e40d3865f96a7f72ca3465/containers/ddev-webserver/ddev-php-files/etc/php/8.4/fpm/pool.d/www.conf

Licence: Apache License 2.0 (`LICENSE` in this folder is the copy from that
repository). The repository has no NOTICE file at that commit.

Change: the upstream `nginx-site-drupal11.conf` is a Go template with one
value. This copy has `{{ .Docroot }}` replaced by `/var/www/html/web` on
line 14. Nothing else is changed. `www.conf` is copied without changes.
