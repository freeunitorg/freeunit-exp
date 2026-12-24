<?php

// The same application with the parts that put its state back.
require dirname(__DIR__, 2) . '/autoload.php';
require __DIR__ . '/app.php';

use FreeUnit\Worker\{Audit, Environment, Front, Globals, Limits, Loop, Statics};

$parts = [new Front(__DIR__ . '/index.php'), new Environment(), new Statics(['']), new Globals(), new Limits(requests: (int) getenv('FU_REQUESTS'))];
if ($log = getenv('FU_AUDIT')) {
  $parts[] = new Audit($log);
}
(new Loop($parts))->run('serve');
