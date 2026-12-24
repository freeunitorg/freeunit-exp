<?php

/**
 * @file
 * FreeUnit worker script for Drupal 12: one warm kernel serves many requests.
 *
 * Environment variables of the Unit application:
 * - DRUPAL_ROOT: the "web" directory. Required.
 * - DRUPAL_WORKER_RELOAD: "custom" or "all" to see changed code at once. For
 *   development only.
 * - DRUPAL_WORKER_DEBUG: "1" adds the header X-Drupal-Worker (pid, number of
 *   the request, memory in MB).
 * - STATIC_AUDIT: a log file for StaticAudit.php. For a test site only.
 *
 * See README.md.
 */

use Drupal\Core\DrupalKernel;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;

// A function, so that no variable of this script is a global.
(static function () {
  $root = realpath((string) getenv('DRUPAL_ROOT'));
  if (!$root || !is_file("$root/autoload.php")) {
    error_log('Drupal worker: DRUPAL_ROOT must be the web directory of Drupal');
    exit(1);
  }
  chdir($root);
  $loader = require "$root/autoload.php";
  require_once __DIR__ . '/Cleaner.php';
  $cleaner = new Cleaner(static fn() => new DrupalKernel('prod', $loader), $loader, $root);

  $reloader = NULL;
  if ($mode = getenv('DRUPAL_WORKER_RELOAD')) {
    require_once __DIR__ . '/Reloader.php';
    $reloader = new Reloader($root, $loader, $mode);
  }
  $audit = getenv('STATIC_AUDIT') ? require __DIR__ . '/StaticAudit.php' : NULL;
  $debug = (bool) getenv('DRUPAL_WORKER_DEBUG');
  $n = 0;
  $failed = $leave = FALSE;

  $handler = static function () use ($cleaner, $reloader, $root, $debug, &$n, &$failed, &$leave) {
    $n++;
    // Unit gives the paths of this file; Drupal builds URLs from SCRIPT_NAME.
    $_SERVER['SCRIPT_NAME'] = $_SERVER['PHP_SELF'] = '/index.php';
    $_SERVER['SCRIPT_FILENAME'] = "$root/index.php";
    $failed = TRUE;
    $request = Request::createFromGlobals();
    try {
      $kernel = $cleaner->begin($request);
      if ($reloader && $reloader->before($kernel) === Reloader::LEAVE) {
        $failed = FALSE;
        $leave = TRUE;
        $reloader->redirect();
        return;
      }
      // Cycles are collected between requests, see Cleaner::end(). Not for what
      // can run long and needs the collector to stay within memory_limit.
      if ($request->isMethodSafe() && !str_contains($request->getPathInfo(), '/cron')) {
        gc_disable();
      }
      $response = $kernel->handle($request);
      if ($debug) {
        $response->headers->set('X-Drupal-Worker', getmypid() . ':' . $n . ':' . round(memory_get_usage() / 1048576, 1));
      }
      $response->send();
      gc_enable();
      $kernel->terminate($request, $response);
      $failed = FALSE;
    }
    catch (BadRequestHttpException $e) {
      // As DrupalKernel::handleException().
      (new Response($e->getMessage(), 400, ['Content-Type' => 'text/plain']))->prepare($request)->send();
      $failed = FALSE;
    }
    catch (\Throwable $e) {
      // Unit does not call the handler of set_exception_handler() in a worker.
      // Core's one logs, sends the 500 page and ends the process with exit().
      ($h = get_exception_handler()) ? $h($e) : throw $e;
    }
  };

  while (unit_handle_request($handler)) {
    if ($leave) {
      break;
    }
    $reloader?->after();
    $go = $cleaner->end($failed);
    $audit && $audit($n);
    if (!$go) {
      error_log("Drupal worker: new process after $n requests: $cleaner->recycle");
      break;
    }
  }
})();
