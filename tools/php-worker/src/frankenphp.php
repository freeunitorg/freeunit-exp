<?php

/** FrankenPHP's function on top of FreeUnit's. Loop::install() loads it. */
function frankenphp_handle_request(callable $callback): bool {
  return \FreeUnit\Worker\Loop::installed()->handle($callback);
}
