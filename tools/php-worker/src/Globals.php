<?php

namespace FreeUnit\Worker;

/**
 * Puts back the global variables: new ones go, changed ones get their value.
 *
 * Not for the workers of Laravel Octane and CodeIgniter: they run in the global
 * scope and count their requests there.
 */
final class Globals extends Part {

  private const SUPER = ['_GET', '_POST', '_COOKIE', '_FILES', '_SERVER', '_REQUEST', '_SESSION', '_ENV'];

  private array $was = [];

  public function boot(Loop $loop): void {
    foreach (array_diff(array_keys($GLOBALS), self::SUPER) as $name) {
      $this->was[$name] = $GLOBALS[$name];
    }
  }

  public function after(Loop $loop): void {
    foreach (array_diff(array_keys($GLOBALS), self::SUPER) as $name) {
      if (!array_key_exists($name, $this->was)) {
        unset($GLOBALS[$name]);
      }
    }
    foreach ($this->was as $name => $value) {
      $GLOBALS[$name] = $value;
    }
  }

}
