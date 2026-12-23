<?php

/**
 * @file
 * Runs PHPUnit with isolated tests in forks of one warm process.
 *
 * Usage, in the directory where you would call vendor/bin/phpunit; nothing in
 * vendor/ or core/ is changed:
 *   php /path/to/forkrunner/phpunit.php -c core [PHPUnit options]
 *
 * PHPUnit's JobRunner is final, but every isolated test goes through the static
 * JobRunnerRegistry, so a class of that name declared here replaces it. PHPUnit
 * 12.5 loads all its classes at the start, thus a bootstrap file or an extension
 * is too late, and autoload.php has to keep PHPUnit from loading its own one.
 *
 * Environment: FORKRUNNER=0 runs plain PHPUnit; FORKRUNNER_VENDOR is the vendor
 * directory if it is neither ./vendor nor ../vendor; FORKRUNNER_OPCACHE=0,
 * FORKRUNNER_LEARN=0 switch one part off; FORKRUNNER_STATS=1 prints counts;
 * FORKRUNNER_INI="a=b c=d" adds settings to the warm process.
 */

declare(strict_types=1);

(static function (): void {
  foreach ([(string) getenv('FORKRUNNER_VENDOR'), getcwd() . '/vendor', getcwd() . '/../vendor'] as $vendor) {
    if ($vendor !== '' && is_file("$vendor/phpunit/phpunit/phpunit")) {
      define('FORKRUNNER_PHPUNIT', realpath($vendor) . '/phpunit/phpunit/phpunit');
      putenv('FORKRUNNER_VENDOR=' . realpath($vendor));
      break;
    }
  }
})();
if (!defined('FORKRUNNER_PHPUNIT')) {
  fwrite(STDERR, "forkrunner: no vendor/phpunit found, set FORKRUNNER_VENDOR\n");
  exit(2);
}
if (getenv('FORKRUNNER') !== '0' && function_exists('pcntl_fork') && is_dir('/proc/self/fd')) {
  require __DIR__ . '/JobRunnerRegistry.php';
  $GLOBALS['_composer_autoload_path'] = __DIR__ . '/autoload.php';
}
require FORKRUNNER_PHPUNIT;
