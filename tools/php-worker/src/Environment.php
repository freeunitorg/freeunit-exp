<?php

namespace FreeUnit\Worker;

/**
 * Puts back the settings of the PHP process that a request has changed.
 *
 * Classic mode does it at the end of every request, worker mode leaves it to
 * the application. The state to return to is the one after the start of the
 * application, so whatever a service sets once, when the first request creates
 * it, is lost: name such settings in $keep.
 */
final class Environment extends Part {

  /** Functions that return the value without an argument and set it with one. */
  private const FUNCTIONS = [
    'umask', 'libxml_use_internal_errors', 'mb_internal_encoding', 'mb_regex_encoding',
    'mb_substitute_character', 'mb_language', 'mb_detect_order',
  ];

  private array $was = [];

  /** @var string[] */
  private array $keep;

  /**
   * @param string[] $keep
   *   Beginnings of names of ini settings that are not put back.
   */
  public function __construct(array $keep = []) {
    // The server takes care of the save handler itself.
    $this->keep = [...$keep, 'session.save_handler'];
  }

  public function boot(Loop $loop): void {
    $this->was = [
      'ini' => ini_get_all(NULL, FALSE),
      'zone' => date_default_timezone_get(),
      'locale' => setlocale(LC_ALL, 0),
      'dir' => getcwd(),
      'env' => getenv(),
      'error' => $this->handler('error'),
      'exception' => $this->handler('exception'),
      'functions' => [],
    ];
    foreach (array_filter(self::FUNCTIONS, 'function_exists') as $f) {
      $this->was['functions'][$f] = $f();
    }
  }

  public function after(Loop $loop): void {
    foreach (array_diff_assoc(ini_get_all(NULL, FALSE), $this->was['ini']) as $name => $_) {
      foreach ($this->keep as $prefix) {
        if (str_starts_with($name, $prefix)) {
          continue 2;
        }
      }
      @ini_set($name, (string) $this->was['ini'][$name]);
    }
    date_default_timezone_set($this->was['zone']);
    if (setlocale(LC_ALL, 0) !== $this->was['locale']) {
      setlocale(LC_ALL, $this->was['locale']);
    }
    chdir($this->was['dir']);
    foreach ($this->was['functions'] as $f => $value) {
      $f($value);
    }
    $now = getenv();
    foreach (array_diff_key($now, $this->was['env']) as $name => $_) {
      putenv($name);
    }
    foreach (array_diff_assoc($this->was['env'], $now) as $name => $value) {
      putenv("$name=$value");
    }
    $this->restore('error');
    $this->restore('exception');
    error_clear_last();
    if (function_exists('libxml_clear_errors')) {
      libxml_clear_errors();
    }
    if (function_exists('http_clear_last_response_headers')) {
      http_clear_last_response_headers();
    }
    // After mt_srand(1) in one request the next ones could be predicted.
    mt_srand();
  }

  private function handler(string $kind): mixed {
    $handler = "set_{$kind}_handler"(NULL);
    "restore_{$kind}_handler"();
    return $handler;
  }

  /** Takes away the handlers that a request has left on the stack. */
  private function restore(string $kind): void {
    while (($now = $this->handler($kind)) !== $this->was[$kind] && $now !== NULL) {
      "restore_{$kind}_handler"();
    }
    if ($now !== $this->was[$kind]) {
      "set_{$kind}_handler"($this->was[$kind]);
    }
  }

}
