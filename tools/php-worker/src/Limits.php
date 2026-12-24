<?php

namespace FreeUnit\Worker;

/** Collects cycles, and ends a process that has grown too big or too old. */
final class Limits extends Part {

  /**
   * @param float $memory
   *   The share of memory_limit that may be in use between two requests.
   * @param int $requests
   *   Requests for each process; 0: no limit here.
   */
  public function __construct(private float $memory = 0.5, private int $requests = 0) {
  }

  public function after(Loop $loop): void {
    if (($gc = gc_status())['roots'] >= $gc['threshold'] / 2) {
      gc_collect_cycles();
    }
    $limit = ini_parse_quantity(ini_get('memory_limit'));
    if ($limit > 0 && ($used = memory_get_usage()) > $limit * $this->memory) {
      $loop->leave ??= sprintf('%.0f MB of memory in use', $used / 1048576);
    }
    if ($this->requests > 0 && $loop->requests >= $this->requests) {
      $loop->leave ??= 'the limit of requests';
    }
  }

}
