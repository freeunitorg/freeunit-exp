<?php

namespace FreeUnit\Worker;

use Symfony\Component\HttpKernel\KernelInterface;
use Symfony\Component\Runtime\RunnerInterface;
use Symfony\Component\Runtime\SymfonyRuntime as Runtime;

/**
 * Symfony's runtime, but the kernel boots before the first request.
 *
 * Symfony's own worker boots it in the first request. Then a time zone that
 * Kernel::boot() sets looks like a change made by that request.
 */
final class SymfonyRuntime extends Runtime {

  /** For the parts, which clean up between two requests. */
  public static ?KernelInterface $kernel = NULL;

  public function getRunner(?object $application): RunnerInterface {
    if ($application instanceof KernelInterface) {
      $application->boot();
      self::$kernel = $application;
    }
    return parent::getRunner($application);
  }

}
