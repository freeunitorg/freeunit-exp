<?php

/**
 * @file
 * FreeUnit worker that runs Drupal console commands (cron, queues, Drush).
 *
 * The process keeps the autoloader and the classes in memory. Each run is a
 * fork of it, so a command starts warm and leaves nothing behind. This process
 * waits for the fork, so a schedule sees the real result:
 * 200 done or skipped, 500 failed, 504 killed at the time limit, 404 no such job.
 *
 * Environment variables of the Unit application:
 * - DRUPAL_ROOT: the "web" directory. Required.
 * - JOBS: JSON, for example
 *   {"cron": {"command": ["system:cron"], "timeout": 240, "once_per": 300}}
 *   The job "cron" runs for a request to /cron. "timeout" is in seconds, 240 by
 *   default. With "once_per" servers that share a database run the job once in
 *   each interval of so many seconds.
 * - DRUPAL_URI: the address of the site, for links in mails.
 * - JOBS_HOST: a name for this server in the records of the runs. The host name
 *   by default; set it if visitors can see the records.
 *
 * See README.md.
 */

use Symfony\Component\Console\Input\ArgvInput;
use Symfony\Component\Console\Output\BufferedOutput;

const FU_JOB_OUTPUT_LIMIT = 8192;

// In a fork these would write to the client in the name of the parent. PHP lets
// a script define a function that "disable_functions" has removed. The condition
// matters: without it PHP defines the function before the check.
if (function_exists('flush') || function_exists('fastcgi_finish_request') || function_exists('unit_finish_request')) {
  error_log('jobs: "disable_functions" of the application must be "flush,fastcgi_finish_request,unit_finish_request"');
  exit(1);
}
else {
  function flush(): void {
  }
}

// A function, so that no variable of this script is a global.
(static function () {
  $fail = static function (string $why): never {
    error_log("jobs: $why");
    exit(1);
  };
  $root = realpath((string) getenv('DRUPAL_ROOT'));
  if (!$root || !is_file("$root/autoload.php")) {
    $fail('DRUPAL_ROOT must be the web directory of Drupal');
  }
  if (!function_exists('pcntl_fork') || !function_exists('posix_kill')) {
    $fail('the PHP extensions pcntl and posix are required');
  }
  $jobs = json_decode((string) getenv('JOBS'), TRUE);
  if (!is_array($jobs) || !$jobs) {
    $fail('JOBS must be a JSON object with at least one job');
  }
  foreach ($jobs as $name => $job) {
    $command = $job['command'] ?? NULL;
    if (!is_array($command) || !$command || $command !== array_filter($command, 'is_string')) {
      $fail("job \"$name\": \"command\" must be a list of strings");
    }
    foreach (['timeout', 'once_per'] as $key) {
      if (isset($job[$key]) && (!is_int($job[$key]) || $job[$key] < 1)) {
        $fail("job \"$name\": \"$key\" must be a positive integer");
      }
    }
  }
  chdir($root);
  $loader = require "$root/autoload.php";
  require_once __DIR__ . '/JobApplication.php';
  $seen = [];

  $child = static function (string $name, array $job, $pipe) use ($loader): never {
    $code = 255;
    $error = '';
    $skipped = FALSE;
    $app = NULL;
    $output = new BufferedOutput();
    // Also reached when the command calls exit() or dies of a fatal error.
    // SIGKILL, because exit() in a fork returns to the request loop of Unit.
    $finish = static function () use (&$code, &$error, &$skipped, &$app, $name, $output, $pipe) {
      $printed = '';
      while (ob_get_level()) {
        $printed = ob_get_clean() . $printed;
      }
      $last = error_get_last();
      if ($code === 255 && $error === '' && $last && ($last['type'] & (E_ERROR | E_COMPILE_ERROR | E_CORE_ERROR))) {
        $error = "$last[message] in $last[file]:$last[line]";
      }
      if (!$skipped) {
        $app?->finished($name, $code);
      }
      $classes = array_merge(get_declared_interfaces(), get_declared_traits(), get_declared_classes());
      $text = substr($printed . $output->fetch() . $error, -FU_JOB_OUTPUT_LIMIT);
      fwrite($pipe, serialize([$code, $skipped, $text, $classes]));
      fflush($pipe);
      posix_kill(getmypid(), SIGKILL);
    };
    register_shutdown_function($finish);
    // What a command prints with echo must not go to Unit from here: the answer
    // to the request belongs to the parent.
    ob_start();
    mt_srand();
    $_SERVER['REQUEST_TIME'] = time();
    $_SERVER['REQUEST_TIME_FLOAT'] = microtime(TRUE);
    $_SERVER['argv'] = ['dr', ...$job['command'], '--no-interaction'];
    $_SERVER['argc'] = count($_SERVER['argv']);
    foreach (['STDIN' => 'r', 'STDOUT' => 'w', 'STDERR' => 'w'] as $stream => $mode) {
      defined($stream) || define($stream, fopen('/dev/null', $mode));
    }
    try {
      $app = new JobApplication($loader, array_filter(['DRUPAL_URI' => getenv('DRUPAL_URI')]));
      $app->setAutoExit(FALSE);
      if (isset($job['once_per']) && !$app->claim($name, $job['once_per'])) {
        $skipped = TRUE;
        $code = 0;
      }
      else {
        $app->started($name, $job['timeout'] ?? 240);
        $code = $app->run(new ArgvInput(), $output);
      }
      // What a new process would run at its end; it releases locks.
      if (function_exists('_drupal_shutdown_function')) {
        _drupal_shutdown_function();
      }
    }
    catch (\Throwable $e) {
      $code = 255;
      $error = get_class($e) . ': ' . $e->getMessage() . ' in ' . $e->getFile() . ':' . $e->getLine();
    }
    $finish();
    exit;
  };

  $handler = static function () use ($jobs, $child, &$seen) {
    $name = trim((string) parse_url($_SERVER['REQUEST_URI'], PHP_URL_PATH), '/');
    header('Content-Type: text/plain; charset=utf-8');
    if (!isset($jobs[$name])) {
      http_response_code(404);
      error_log('jobs: unknown job ' . json_encode($name));
      return;
    }
    $job = $jobs[$name];
    $timeout = $job['timeout'] ?? 240;
    $start = hrtime(TRUE);
    $pair = stream_socket_pair(STREAM_PF_UNIX, STREAM_SOCK_STREAM, 0);
    $pid = $pair ? pcntl_fork() : -1;
    if ($pid === -1) {
      http_response_code(500);
      error_log("jobs: $name: cannot start a process");
      return;
    }
    if ($pid === 0) {
      fclose($pair[0]);
      // Its own group, so that the time limit also ends what the command started.
      posix_setpgid(0, 0);
      $child($name, $job, $pair[1]);
    }
    @posix_setpgid($pid, $pid);
    fclose($pair[1]);
    $pipe = $pair[0];
    stream_set_blocking($pipe, FALSE);
    $answer = '';
    $late = FALSE;
    while (TRUE) {
      $left = $timeout - (hrtime(TRUE) - $start) / 1e9;
      if ($left <= 0) {
        $late = TRUE;
        break;
      }
      $read = [$pipe];
      $write = $except = NULL;
      // One second at most: a process that the command left behind may hold the
      // other end of the pipe after the command itself is gone.
      if (@stream_select($read, $write, $except, 0, (int) (min($left, 1) * 1e6) - 1)) {
        $data = fread($pipe, 1 << 20);
        if ($data === '' && feof($pipe)) {
          break;
        }
        $answer .= $data;
      }
      elseif (pcntl_waitpid($pid, $status, WNOHANG) === $pid) {
        $answer .= stream_get_contents($pipe);
        break;
      }
    }
    fclose($pipe);
    @posix_kill(-$pid, SIGKILL);
    pcntl_waitpid($pid, $status);
    [$code, $skipped, $text, $classes] = $late ? [-1, FALSE, '', []]
      : (@unserialize($answer, ['allowed_classes' => FALSE]) ?: [-1, FALSE, '', []]);
    $ms = (int) ((hrtime(TRUE) - $start) / 1e6);
    if ($code === 0) {
      if ($skipped) {
        error_log("jobs: $name: skipped, already started in this interval of {$job['once_per']} s");
      }
      echo $skipped ? "skipped\n" : "done in $ms ms\n$text";
    }
    else {
      http_response_code($late ? 504 : 500);
      $why = $late ? "killed after $timeout s" : ($code < 0 ? 'the process died' : "exit code $code");
      error_log("jobs: $name: $why" . (trim($text) === '' ? '' : ': ' . substr(trim($text), -500)));
      echo "$why\n$text";
      return;
    }
    // Load what the command loaded, for the runs to come. Not the classes of
    // modules: their namespaces are known only after a bootstrap, and Composer
    // would remember them as missing.
    foreach ($classes as $class) {
      if (!isset($seen[$class]) && !preg_match('/^Drupal\\\\(?!Core\\\\|Component\\\\)/', $class)) {
        $seen[$class] = TRUE;
        try {
          class_exists($class) || interface_exists($class) || trait_exists($class);
        }
        catch (\Throwable) {
          // It needs something that only a bootstrap brings.
        }
      }
    }
  };

  while (unit_handle_request($handler)) {
  }
})();
