<?php

namespace FreeUnit\Worker;

/** Collects cycles, and ends a process that has failed or grown too big or old. */
final class Limits extends Part {

  /**
   * @param float $memory
   *   The share of memory_limit that may be in use between two requests.
   * @param int $requests
   *   Requests for each process; 0: no limit here.
   * @param bool $errors
   *   Whether a process ends after an answer 500. Nobody knows what the error
   *   has left behind: a service with a lost connection fails for ever. When
   *   every request fails, this costs no more than classic mode.
   */
  public function __construct(private float $memory = 0.5, private int $requests = 0, private bool $errors = TRUE) {
  }

  public function after(Loop $loop): void {
    if (($gc = gc_status())['roots'] >= $gc['threshold'] / 2) {
      gc_collect_cycles();
    }
    $limit = ini_parse_quantity(ini_get('memory_limit'));
    if ($limit > 0 && ($used = memory_get_usage()) > $limit * $this->memory) {
      $loop->leave ??= sprintf('%.0f MB of memory in use', $used / 1048576);
    }
    if ($this->errors && $loop->status === 500) {
      $loop->leave ??= 'an answer 500';
    }
    if ($this->requests > 0 && $loop->requests >= $this->requests) {
      $loop->leave ??= 'the limit of requests';
    }
  }

}
