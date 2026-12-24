<?php

// The worker that everybody writes first. "fu-worker check" must refuse it.
require __DIR__ . '/app.php';
require dirname(__DIR__, 2) . '/autoload.php';

use FreeUnit\Worker\{Audit, Loop};

(new Loop([new Audit(getenv('FU_AUDIT'))]))->run('serve');
