<?php

declare(strict_types=1);

namespace TestSnapshot;

use Drupal\Core\Database\Database;
use Drupal\Core\Database\Statement\FetchAs;
use Drupal\Core\Site\Settings;

/**
 * Installs a test site once per set of installation parameters (SQLite only).
 *
 * The state is taken where install_drupal() returns, so all that BrowserTestBase
 * does after that (initSettings, initKernel, initConfig) still runs for every
 * test. The key holds everything that goes into the installation. The snapshots
 * live as long as the directory DRUPAL_TEST_SNAPSHOT: use a new one for each
 * test run, because the key does not see changes of the code.
 */
final class InstallSnapshot {

  /**
   * Replaces install_drupal($class_loader, $parameters) in a functional test.
   */
  public static function install(object $class_loader, array $parameters, string $site, string $prefix, object $root_user): void {
    $snapshot = self::locate($parameters, $site, $prefix);
    if ($snapshot === NULL) {
      self::log('unsupported');
      install_drupal($class_loader, $parameters);
      return;
    }
    if (is_file("$snapshot/meta.json")) {
      self::restore($snapshot, $class_loader, $site, $prefix, $root_user);
      self::log('restored');
      return;
    }
    if (is_file("$snapshot.refused")) {
      install_drupal($class_loader, $parameters);
      self::log('refused');
      return;
    }
    install_drupal($class_loader, $parameters);
    self::log(self::save($snapshot, $site, $prefix, $root_user) ? 'saved' : 'refused');
  }

  /**
   * The directory of the snapshot, or NULL if this test cannot have one.
   */
  private static function locate(array $parameters, string $site, string $prefix): ?string {
    $driver = $parameters['forms']['install_settings_form']['driver'] ?? Database::getConnectionInfo('simpletest_original_default')['default']['namespace'] ?? '';
    if (!str_ends_with($driver, '\\sqlite') || is_file(self::database($prefix))) {
      return NULL;
    }
    // A test that puts other files into its site directory is on its own.
    $files = array_diff(scandir(DRUPAL_ROOT . '/' . $site), ['.', '..', 'settings.php', 'services.yml', 'error.log']);
    if ($files) {
      return NULL;
    }
    unset($parameters['forms']['install_configure_form']['account']['pass']);
    $parts = [
      serialize($parameters),
      file_get_contents(DRUPAL_ROOT . "/$site/settings.php"),
      file_get_contents(DRUPAL_ROOT . "/$site/services.yml"),
      serialize($GLOBALS['conf'] ?? NULL),
      serialize($GLOBALS['config'] ?? NULL),
      date_default_timezone_get(),
    ];
    $key = hash('sha256', str_replace(self::id($prefix), '########', implode("\0", $parts)));
    return getenv('DRUPAL_TEST_SNAPSHOT') . '/' . substr($key, 0, 24);
  }

  private static function id(string $prefix): string {
    preg_match('/(\d{8})$/', $prefix, $m) || throw new \LogicException("Unexpected database prefix $prefix");
    return $m[1];
  }

  private static function database(string $prefix): string {
    $info = Database::getConnectionInfo('simpletest_original_default')['default'] ?? Database::getConnectionInfo('default')['default'];
    return $info['database'] . '-' . $prefix;
  }

  private static function save(string $snapshot, string $site, string $prefix, object $root_user): bool {
    $id = self::id($prefix);
    // The number of the test site must not hide in a place that restore() does
    // not know.
    $connection = Database::getConnection();
    foreach ($connection->schema()->findTables('%') as $table) {
      if ($table === 'router') {
        continue;
      }
      foreach ($connection->query('SELECT * FROM {' . $table . '}', [], ['fetch' => FetchAs::Associative]) as $row) {
        if (str_contains(implode("\0", array_map(strval(...), $row)), $id)) {
          file_put_contents("$snapshot.refused", "table $table\n");
          return FALSE;
        }
      }
    }
    $database = self::database($prefix);
    if ($connection->inTransaction() || is_file("$database-journal") || is_file("$database-wal")) {
      return FALSE;
    }
    $temporary = $snapshot . '.' . getmypid();
    mkdir($temporary, 0777, TRUE);
    copy($database, "$temporary/database");
    self::copyTree(DRUPAL_ROOT . '/' . $site, "$temporary/site");
    file_put_contents("$temporary/meta.json", json_encode(['id' => $id, 'pass' => $root_user->passRaw, 'time' => time()]));
    // Atomic: a concurrent process may have been faster.
    if (!@rename($temporary, $snapshot)) {
      self::removeTree($temporary);
    }
    return TRUE;
  }

  private static function restore(string $snapshot, object $class_loader, string $site, string $prefix, object $root_user): void {
    $meta = json_decode(file_get_contents("$snapshot/meta.json"), TRUE);
    $id = self::id($prefix);
    copy("$snapshot/database", self::database($prefix));
    $path = DRUPAL_ROOT . '/' . $site;
    @unlink("$path/settings.php");
    @unlink("$path/services.yml");
    self::copyTree("$snapshot/site", $path, $meta['id'], $id);
    // User 1 of the snapshot has the password of the test that installed it.
    $root_user->passRaw = $meta['pass'];
    if (isset($root_user->pass_raw)) {
      $root_user->pass_raw = $meta['pass'];
    }

    Settings::initialize(DRUPAL_ROOT, $site, $class_loader);
    $connection = Database::getConnection();
    $transaction = $connection->startTransaction();
    foreach ($connection->query('SELECT * FROM {router} WHERE path LIKE :id OR route LIKE :id OR pattern_outline LIKE :id', [':id' => '%' . $meta['id'] . '%'], ['fetch' => FetchAs::Associative])->fetchAll() as $row) {
      $fields = str_replace($meta['id'], $id, $row);
      $connection->update('router')->fields($fields)->condition('name', $row['name'])->execute();
    }
    // The site was installed now, as far as the test can see.
    $now = time();
    $connection->update('users_field_data')->fields(['created' => $now, 'changed' => $now])->condition('created', $meta['time'] - 600, '>')->execute();
    $connection->update('key_value')->fields(['value' => serialize($now)])->condition('collection', 'state')->condition('name', 'install_time')->execute();
    $transaction->commitOrRelease();
  }

  private static function copyTree(string $from, string $to, string $old = '', string $new = ''): void {
    if (!is_dir($to)) {
      mkdir($to, 0777, TRUE);
    }
    foreach (array_diff(scandir($from), ['.', '..', 'error.log']) as $name) {
      if (is_dir("$from/$name")) {
        self::copyTree("$from/$name", "$to/$name", $old, $new);
      }
      else {
        $data = file_get_contents("$from/$name");
        file_put_contents("$to/$name", $old === '' ? $data : str_replace($old, $new, $data));
      }
      chmod("$to/$name", fileperms("$from/$name") & 0777);
    }
  }

  private static function removeTree(string $path): void {
    foreach (array_diff(scandir($path), ['.', '..']) as $name) {
      chmod("$path/$name", 0777);
      is_dir("$path/$name") ? self::removeTree("$path/$name") : unlink("$path/$name");
    }
    rmdir($path);
  }

  private static function log(string $what): void {
    file_put_contents(getenv('DRUPAL_TEST_SNAPSHOT') . '/log', $what . "\n", FILE_APPEND | LOCK_EX);
  }

}
