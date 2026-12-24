<?php

namespace FreeUnit\Worker;

/** One brick of a worker. */
abstract class Part {

  /** Once: the application has started, no request was served yet. */
  public function boot(Loop $loop): void {
  }

  /** In a request, before the application. FALSE: this part has answered. */
  public function before(Loop $loop): bool {
    return TRUE;
  }

  /** Between two requests. It may set $loop->leave. */
  public function after(Loop $loop): void {
  }

}
