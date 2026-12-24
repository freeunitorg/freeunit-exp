<?php

namespace FreeUnit\Worker;

/**
 * Puts back static properties and the "static $x" variables of functions.
 *
 * For code that was written for classic mode. A property gets the value that it
 * had after the start, or the declared one when its class was loaded later. A
 * variable of a function always gets the declared value. An object that stays
 * in a property keeps what a request changed inside it.
 */
final class Statics extends Part {

  /** @var array<string, true> */
  private array $seen = [];

  /** @var array<array{\ReflectionProperty, mixed}> */
  private array $values = [];

  /** @var \ReflectionProperty[]  Typed, without a default value. */
  private array $fixed = [];

  /**
   * @param string[] $prefixes
   *   Beginnings of the class names; '' takes all classes. Functions are always
   *   put back.
   * @param string[] $keep
   *   What must stay: "Class::property" or "function". The server cannot keep
   *   the variables of one method: leave its class out of $prefixes, which keeps
   *   its static properties too.
   */
  public function __construct(private array $prefixes, private array $keep = []) {
  }

  public function boot(Loop $loop): void {
    $this->collect(TRUE);
    if (!function_exists('unit_reset_statics')) {
      error_log('worker: this FreeUnit has no unit_reset_statics(), static variables of functions stay between requests');
    }
  }

  public function after(Loop $loop): void {
    $this->collect(FALSE);
    foreach ($this->values as [$property, $value]) {
      $property->setValue(NULL, $value);
    }
    foreach ($this->fixed as $i => $property) {
      if ($property->isInitialized()) {
        error_log("worker: $property->class::\$$property->name has a type and no default value, so it stays between requests");
        unset($this->fixed[$i]);
      }
    }
    if (function_exists('unit_reset_statics')) {
      $functions = array_filter($this->keep, fn($name) => !str_contains($name, '::'));
      unit_reset_statics($this->prefixes, array_fill_keys(array_map(strtolower(...), $functions), TRUE));
    }
  }

  private function collect(bool $start): void {
    foreach (get_declared_classes() as $name) {
      if (isset($this->seen[$name])) {
        continue;
      }
      $this->seen[$name] = TRUE;
      $class = new \ReflectionClass($name);
      if ($class->isInternal() || $class->getNamespaceName() === __NAMESPACE__ || !$this->isMine($name)) {
        continue;
      }
      foreach ($class->getProperties(\ReflectionProperty::IS_STATIC) as $p) {
        if ($p->class !== $name || in_array("$name::$p->name", $this->keep, TRUE)) {
          continue;
        }
        if ($start && $p->isInitialized()) {
          $this->values[] = [$p, $p->getValue()];
        }
        elseif ($p->hasDefaultValue()) {
          $this->values[] = [$p, $p->getDefaultValue()];
        }
        else {
          $this->fixed[] = $p;
        }
      }
    }
  }

  private function isMine(string $class): bool {
    foreach ($this->prefixes as $prefix) {
      if ($prefix === '' || stripos($class, $prefix) === 0) {
        return TRUE;
      }
    }
    return FALSE;
  }

}
