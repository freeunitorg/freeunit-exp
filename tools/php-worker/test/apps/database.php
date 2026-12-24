<?php

/**
 * What a request can leave behind in a database connection.
 *
 * The three applications share this file, apps.sh copies it.  $run executes a
 * statement, $rows returns the rows of a query, $begin starts a transaction in
 * the way of the framework.  The table stays empty: nothing here commits.
 */
function probeDatabase(string $what, bool $pg, Closure $run, Closure $rows, Closure $begin): array {
  switch ($what) {
    case 'setup':
      $run('CREATE TABLE IF NOT EXISTS probe (n int)');
      break;

    case 'begin':
      $begin();
      $run('INSERT INTO probe VALUES (1)');
      break;

    case 'raw':
      $run('BEGIN');
      $run('INSERT INTO probe VALUES (1)');
      break;

    case 'error':
      $begin();
      $run('INSERT INTO probe VALUES (1)');
      throw new RuntimeException('an error in a transaction');

    case 'settings':
      foreach ($pg ? ["TimeZone = 'Asia/Tokyo'", 'search_path = pg_catalog', 'statement_timeout = 5000']
        : ["time_zone = '+09:00'", "sql_mode = 'ANSI'", '@leak = 1'] as $setting) {
        $run("SET $setting");
      }
      break;

    case 'temporary':
      // The second time it fails if the connection is still the same.
      $run('CREATE TEMPORARY TABLE leak (n int)');
      break;

    case 'lock':
      $rows($pg ? 'SELECT pg_try_advisory_lock(42)' : "SELECT GET_LOCK('leak', 0)");
      break;

    case 'cut':
      // As a restart of the database: all other connections are gone.
      if ($pg) {
        $rows('SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = current_user AND pid <> pg_backend_pid()');
      }
      else {
        foreach ($rows('SELECT id FROM information_schema.processlist WHERE id <> CONNECTION_ID()') as $row) {
          // One that has just ended by itself cannot be killed.
          try {
            $run('KILL ' . array_values((array) $row)[0]);
          }
          catch (Throwable) {
          }
        }
      }
      break;
  }
  if ($what !== 'state') {
    return [$what];
  }
  // Written so that a query that does not see its table still works.
  return array_map(fn($row) => (array) $row, [
    ...$rows('SELECT count(*) AS found FROM ' . ($pg ? 'public.' : '') . 'probe'),
    ...$rows($pg
      ? "SELECT current_setting('TimeZone') AS zone, current_setting('search_path') AS path, current_setting('statement_timeout') AS timeout, (SELECT count(*) FROM pg_locks WHERE locktype = 'advisory') AS locks"
      : "SELECT @@SESSION.time_zone AS zone, @@SESSION.sql_mode AS mode, @leak AS leak, IS_USED_LOCK('leak') IS NOT NULL AS locks"),
  ]);
}
