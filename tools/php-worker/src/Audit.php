<?php

namespace FreeUnit\Worker;

/**
 * Logs the state that one request has left for the next one.
 *
 * Put it last: it then sees what the other parts did not put back. For a test
 * site only, it looks at every class for each request.
 */
final class Audit extends Part {

  private const SUPER = ['_GET', '_POST', '_COOKIE', '_FILES', '_SERVER', '_REQUEST', '_SESSION', '_ENV'];

  private ?array $last = NULL;

  /**
   * @param string $log
   *   A file; "fu-worker check --audit" reads it.
   * @param string[] $prefixes
   *   Beginnings of the class names; '' takes all classes.
   */
  public function __construct(private string $log, private array $prefixes = ['']) {
  }

  public function after(Loop $loop): void {
    $now = $this->state();
    // The first request fills caches, so the comparison starts after it.
    foreach (array_intersect_key($now, $this->last ?? []) as $name => $value) {
      if ($this->last[$name] !== $value) {
        $path = strtok($_SERVER['REQUEST_URI'] ?? '?', '?');
        file_put_contents($this->log, "$path\t$name\t{$this->text($this->last[$name])} => {$this->text($value)}\n", FILE_APPEND);
      }
    }
    $this->last = $now;
  }

  private function state(): array {
    $now = [];
    foreach (get_declared_classes() as $c) {
      $class = new \ReflectionClass($c);
      if ($class->isInternal() || $class->getNamespaceName() === __NAMESPACE__ || !array_filter($this->prefixes, fn($p) => $p === '' || stripos($c, $p) === 0)) {
        continue;
      }
      foreach ($class->getProperties(\ReflectionProperty::IS_STATIC) as $p) {
        if ($p->class === $c && $p->isInitialized()) {
          $now["$c::\$$p->name"] = $this->sum($p->getValue());
        }
      }
      foreach ($class->getMethods() as $m) {
        if ($m->class === $c) {
          foreach ($m->getStaticVariables() as $k => $v) {
            $now["$c::$m->name() static \$$k"] = $this->sum($v);
          }
        }
      }
    }
    foreach (get_defined_functions()['user'] as $f) {
      foreach ((new \ReflectionFunction($f))->getStaticVariables() as $k => $v) {
        $now["$f() static \$$k"] = $this->sum($v);
      }
    }
    foreach (array_diff(array_keys($GLOBALS), self::SUPER) as $k) {
      $now["global \$$k"] = $this->sum($GLOBALS[$k]);
    }
    foreach (ini_get_all(NULL, FALSE) as $k => $v) {
      $now["ini $k"] = $v;
    }
    return $now + [
      'time zone' => date_default_timezone_get(),
      'locale' => setlocale(LC_ALL, 0),
      'umask' => umask(),
      'directory' => getcwd(),
    ];
  }

  /** A short picture of a value that can be compared and printed. */
  private function sum(mixed $v, int $depth = 0): mixed {
    return match (TRUE) {
      is_object($v) => $v::class,
      is_resource($v) => 'resource',
      is_string($v) => substr($v, 0, 60),
      is_array($v) => $depth > 1 || count($v) > 50 ? 'array(' . count($v) . ')' : array_map(fn($x) => $this->sum($x, $depth + 1), $v),
      default => $v,
    };
  }

  private function text(mixed $v): string {
    return substr((string) json_encode($v, JSON_PARTIAL_OUTPUT_ON_ERROR | JSON_UNESCAPED_SLASHES | JSON_UNESCAPED_UNICODE), 0, 80);
  }

}
