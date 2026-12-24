<?php

namespace App;

use Symfony\Component\HttpKernel\Bundle\Bundle;

/** Sets the time zone when the kernel boots: once for a worker process. */
class AppBundle extends Bundle {

  public function boot(): void {
    date_default_timezone_set('Europe/Berlin');
  }

}
