<?php

namespace FreeUnit\Worker;

use CodeIgniter\Database\Config;
use Illuminate\Container\Container;

/**
 * Closes the database connections that a request has used.
 *
 * Classic mode does it at the end of every request. A connection that stays
 * open gives the next visitor the open transaction, the settings, the locks and
 * the temporary tables of the last one, and after a restart of the database it
 * is an error. The framework connects again when it needs to. To save that
 * time use persistent connections, with the same care as in classic mode: PHP
 * rolls back and connects again when needed, but the settings stay.
 */
final class Databases extends Part {

  /** @param \Closure(): void $close Closes all that is open. */
  public function __construct(private \Closure $close) {
  }

  /** What the start of the application has opened may be old at a request. */
  public function boot(Loop $loop): void {
    $this->after($loop);
  }

  public function after(Loop $loop): void {
    try {
      ($this->close)();
    }
    catch (\Throwable $e) {
      $loop->leave ??= 'cannot close a database connection: ' . $e->getMessage();
    }
  }

  public static function laravel(): self {
    return new self(static function (): void {
      $app = Container::getInstance();
      foreach ($app->resolved('db') ? $app->make('db')->getConnections() : [] as $connection) {
        self::rollBack($connection->getRawPdo());
        self::rollBack($connection->getRawReadPdo());
        $connection->disconnect();
      }
    });
  }

  public static function symfony(): self {
    return new self(static function (): void {
      $container = SymfonyRuntime::$kernel->getContainer();
      $names = $container->hasParameter('doctrine.connections') ? $container->getParameter('doctrine.connections') : [];
      foreach ($names as $id) {
        if ($container->initialized($id) && ($connection = $container->get($id))->isConnected()) {
          self::rollBack($connection->getNativeConnection());
          $connection->close();
        }
      }
    });
  }

  public static function codeigniter(): self {
    return new self(static function (): void {
      if (!class_exists(Config::class, FALSE)) {
        return;
      }
      // With an empty list the next request connects only if it needs to.
      $take = static function (): array {
        [$all, static::$instances] = [static::$instances, []];
        return $all;
      };
      foreach ($take->bindTo(NULL, Config::class)() as $connection) {
        self::rollBack($connection->connID);
        $connection->close();
      }
    });
  }

  /** For a connection that lives on: a persistent one, or one with two owners. */
  private static function rollBack(mixed $native): void {
    try {
      if ($native instanceof \PDO && $native->inTransaction()) {
        $native->rollBack();
      }
      elseif ($native instanceof \PgSql\Connection && pg_transaction_status($native) !== PGSQL_TRANSACTION_IDLE) {
        @pg_query($native, 'ROLLBACK');
      }
    }
    catch (\PDOException) {
      // The connection is lost, and the transaction with it.
    }
  }

}
