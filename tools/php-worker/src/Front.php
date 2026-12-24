<?php

namespace FreeUnit\Worker;

/**
 * Names the front controller in $_SERVER, as classic mode does.
 *
 * FreeUnit gives the paths of the worker script, and frameworks build URLs and
 * routes from them.
 */
final class Front extends Part {

  public function __construct(private string $file) {
  }

  public function before(Loop $loop): bool {
    $_SERVER['SCRIPT_FILENAME'] = $this->file;
    $_SERVER['SCRIPT_NAME'] = $_SERVER['PHP_SELF'] = '/' . basename($this->file);
    return TRUE;
  }

}
