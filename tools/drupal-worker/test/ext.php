<?php
// "Another process": php ext.php name <text> | install <module> | uninstall <module> | cr | tz <zone>. CLI, cwd = web, as the site's user.
use Drupal\Core\DrupalKernel; use Symfony\Component\HttpFoundation\Request;
$loader = require 'autoload.php';
$r = Request::create('http://127.0.0.1/'); $k = DrupalKernel::createFromRequest($r, $loader, 'prod'); $k->boot(); $k->preHandle($r);
[, $op, $arg] = $argv + [2 => NULL];
match ($op) {
  'name' => \Drupal::configFactory()->getEditable('system.site')->set('name', $arg)->save(),
  'tz' => \Drupal::configFactory()->getEditable('system.date')->set('timezone.default', $arg)->save(),
  'install' => \Drupal::service('module_installer')->install([$arg]),
  'uninstall' => \Drupal::service('module_installer')->uninstall([$arg]),
  'cr' => drupal_flush_all_caches(),
};
echo "$op $arg done\n";
