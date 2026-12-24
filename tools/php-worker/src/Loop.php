<?php

namespace FreeUnit\Worker;

/**
 * The one place where a worker script meets the server.
 *
 * Every worker waits for its requests through handle(), so the parts are added
 * here once and work for each framework. An application without a worker of its
 * own calls run(). A framework that has a worker for FrankenPHP gets here
 * through frankenphp_handle_request(), see install().
 */
final class Loop {

  /** Why this process must be replaced, or NULL. The parts set it. */
  public ?string $leave = NULL;

  /** Requests that this process has served. */
  public int $requests = 0;

  /** The status of the last answer. */
  public int $status = 0;

  private static ?self $installed = NULL;

  /** @param Part[] $parts */
  public function __construct(private array $parts) {
  }

  /**
   * Makes the unchanged FrankenPHP worker of a framework run on FreeUnit.
   *
   * Symfony, Laravel Octane and CodeIgniter look for the variable and call this
   * one function. They need nothing else of FrankenPHP.
   */
  public static function install(array $parts): self {
    $_SERVER['FRANKENPHP_WORKER'] = $_ENV['FRANKENPHP_WORKER'] = '1';
    // CodeIgniter takes a start without a request method for the command line.
    $_SERVER['REQUEST_METHOD'] ??= 'GET';
    // FreeUnit gives "environment" to getenv() only, Symfony reads $_SERVER.
    $_SERVER += getenv();
    if (!function_exists('frankenphp_handle_request')) {
      require __DIR__ . '/frankenphp.php';
    }
    return self::$installed = new self($parts);
  }

  public static function installed(): self {
    return self::$installed ?? throw new \LogicException('Loop::install() was not called');
  }

  /**
   * Serves one request. FALSE: the worker script must end.
   *
   * The parts clean up at the start of the next call, not at the end of this
   * one, because a framework does its own cleanup between two calls.
   */
  public function handle(callable $app): bool {
    foreach ($this->parts as $part) {
      $this->requests ? $part->after($this) : $part->boot($this);
    }
    if ($this->leave !== NULL) {
      error_log("worker: new process after $this->requests requests: $this->leave");
      return FALSE;
    }
    return unit_handle_request(function () use ($app): void {
      $this->requests++;
      foreach ($this->parts as $part) {
        if (!$part->before($this)) {
          return;
        }
      }
      $app();
      $this->status = (int) http_response_code();
    });
  }

  /** The whole loop, for an application that has none. */
  public function run(callable $app): void {
    while ($this->handle($app)) {
    }
  }

}
