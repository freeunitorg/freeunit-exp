<?php

/**
 * Finds state that still differs after the cleanup. Set STATIC_AUDIT=<log file>.
 *
 * After each request it walks all static properties, all "static $x" in
 * functions and methods and all globals, and logs the ones whose content
 * changed since the last request. Slow (tens of ms): for a test site only.
 */
return (static function () {
  $log = getenv('STATIC_AUDIT');
  $last = NULL;
  $sum = static function ($v, $d = 0) use (&$sum) {
    if (is_object($v)) {
      return $v instanceof \Closure ? 'Closure' : get_class($v) . (($v instanceof \Countable) && str_starts_with(get_class($v), 'Spl') ? '#' . count($v) : '#' . spl_object_id($v));
    }
    if (is_array($v)) {
      if ($d > 3 || count($v) > 200) {
        return 'array(' . count($v) . ')';
      }
      return array_map(fn($x) => $sum($x, $d + 1), $v);
    }
    return is_string($v) ? substr($v, 0, 60) : $v;
  };
  return static function (int $n) use ($log, &$last, $sum) {
    $now = [];
    foreach (get_declared_classes() as $c) {
      $r = new \ReflectionClass($c);
      if ($r->isInternal()) {
        continue;
      }
      foreach ($r->getProperties(\ReflectionProperty::IS_STATIC) as $p) {
        if ($p->class === $c && $p->isInitialized()) {
          $now["$c::\$$p->name"] = $sum($p->getValue());
        }
      }
      foreach ($r->getMethods() as $m) {
        if ($m->class === $c && $m->isUserDefined()) {
          foreach ($m->getStaticVariables() as $k => $v) {
            $now["$c::$m->name()\$$k"] = $sum($v);
          }
        }
      }
    }
    foreach (get_defined_functions()['user'] as $f) {
      foreach ((new \ReflectionFunction($f))->getStaticVariables() as $k => $v) {
        $now["$f()\$$k"] = $sum($v);
      }
    }
    foreach ($GLOBALS as $k => $v) {
      if ($k[0] !== '_' || $k === '_current_view') {
        $now["GLOBAL $k"] = $sum($v);
      }
    }
    foreach ($last ?? [] as $k => $old) {
      if (($now[$k] ?? NULL) !== $old) {
        file_put_contents($log, "$n\t{$_SERVER['REQUEST_URI']}\t$k\t" . substr(json_encode($old, JSON_PARTIAL_OUTPUT_ON_ERROR), 0, 200) . ' => ' . substr(json_encode($now[$k] ?? NULL, JSON_PARTIAL_OUTPUT_ON_ERROR), 0, 200) . "\n", FILE_APPEND);
      }
    }
    $last = $now;
  };
})();
