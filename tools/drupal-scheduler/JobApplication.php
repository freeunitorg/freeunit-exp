<?php

use Drupal\Core\Command\DrupalApplication;

/**
 * Drupal's console application that can also claim and record a run.
 */
final class JobApplication extends DrupalApplication {

  /**
   * How many runs of each job are kept.
   */
  private const RUNS = 20;

  /**
   * The current run, see started().
   */
  private array $run = [];

  /**
   * Claims the current interval of a job for this server.
   *
   * The database that the servers share decides. An interval is claimed when
   * the job starts: if the job then fails, it is not repeated before the next.
   *
   * @return bool
   *   FALSE if a server has already started the job in this interval.
   */
  public function claim(string $name, int $seconds): bool {
    if (!$this->bootstrap()) {
      throw new \RuntimeException('Drupal does not start, so the job is not claimed');
    }
    $slot = intdiv(time(), $seconds);
    return $this->locked($name, static function () use ($name, $slot) {
      $store = \Drupal::keyValue('freeunit_jobs');
      // ">=", so that a server whose clock is behind does not run it again.
      if ((int) $store->get($name, 0) >= $slot) {
        return FALSE;
      }
      $store->set($name, $slot);
      return TRUE;
    });
  }

  /**
   * Records the start of a run.
   *
   * The key-value collection "freeunit_jobs.runs" has one entry for each job: a
   * list of its last runs, the newest first. A run is an array:
   * - id: string, unique.
   * - host: string, JOBS_HOST or the host name of the server.
   * - started: float, Unix time.
   * - timeout: int, seconds.
   * - finished: float, or NULL. A run that has none after "timeout" seconds was
   *   killed: nothing is left that could record it.
   * - code: int, or NULL: the exit code, 0 for success.
   *
   * A record is for people. If it cannot be written, the job runs all the same.
   */
  public function started(string $name, int $timeout): void {
    $this->run = [
      'id' => bin2hex(random_bytes(8)),
      'host' => getenv('JOBS_HOST') ?: (string) gethostname(),
      'started' => microtime(TRUE),
      'timeout' => $timeout,
      'finished' => NULL,
      'code' => NULL,
    ];
    $this->record($name);
  }

  /**
   * Records the end of the run.
   */
  public function finished(string $name, int $code): void {
    if ($this->run) {
      $this->run = ['finished' => microtime(TRUE), 'code' => $code] + $this->run;
      $this->record($name);
    }
  }

  /**
   * Writes the current run to the list of the job.
   */
  private function record(string $name): void {
    try {
      if (!$this->bootstrap()) {
        return;
      }
      $this->locked($name, function () use ($name) {
        $store = \Drupal::keyValue('freeunit_jobs.runs');
        $runs = array_column($store->get($name, []), NULL, 'id');
        $runs = [$this->run['id'] => $this->run] + $runs;
        usort($runs, static fn ($a, $b) => $b['started'] <=> $a['started']);
        $store->set($name, array_slice($runs, 0, self::RUNS));
      });
    }
    catch (\Throwable $e) {
      error_log("jobs: $name: the run is not recorded: " . $e->getMessage());
    }
  }

  /**
   * Calls a function while no other server does so for this job.
   */
  private function locked(string $name, callable $do): mixed {
    $lock = \Drupal::lock();
    for ($try = 0; !$lock->acquire("freeunit_jobs:$name", 10); $try++) {
      if ($try === 10) {
        throw new \RuntimeException('no lock for the job');
      }
      $lock->wait("freeunit_jobs:$name", 1);
    }
    try {
      return $do();
    }
    finally {
      $lock->release("freeunit_jobs:$name");
    }
  }

}
