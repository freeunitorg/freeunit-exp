<?php

/**
 * @file
 * Loads the classes of this package without Composer's autoloader.
 *
 * A worker script needs them before the framework starts, and Symfony's
 * vendor/autoload_runtime.php does nothing when vendor/autoload.php was loaded
 * before it.
 */

spl_autoload_register(static function (string $class): void {
  if (str_starts_with($class, 'FreeUnit\\Worker\\')) {
    $file = __DIR__ . '/src/' . strtr(substr($class, 16), '\\', '/') . '.php';
    if (is_file($file)) {
      require $file;
    }
  }
});
