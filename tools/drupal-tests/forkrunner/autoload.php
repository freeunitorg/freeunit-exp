<?php

/**
 * @file
 * The autoloader of the project, under a path that has no class map beside it.
 *
 * PHPUnit loads every class of the class map next to PHPUNIT_COMPOSER_INSTALL
 * with require_once and would declare JobRunnerRegistry a second time.
 */

return require getenv('FORKRUNNER_VENDOR') . '/autoload.php';
