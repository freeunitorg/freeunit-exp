<?php

declare(strict_types=1);

namespace PHPUnit\Util\PHP;

use PHPUnit\Event\Facade;
use PHPUnit\Framework\ChildProcessResultProcessor;
use PHPUnit\Framework\Test;
use PHPUnit\Runner\CodeCoverage;
use PHPUnit\TestRunner\TestResult\PassedTests;

/**
 * Stands in for PHPUnit's class of the same name (PHPUnit 12.5).
 *
 * Test jobs go to a warm process ("zygote") that forks one child per job. The
 * child evaluates the very code that PHPUnit rendered for a new php process.
 * All that the zygote cannot do goes to PHPUnit's own JobRunner.
 */
final class JobRunnerRegistry {

  private static ?JobRunner $runner = NULL;
  private static ?ChildProcessResultProcessor $processor = NULL;
  private static bool $replaced = FALSE;

  /**
   * Zygotes, keyed by their command line.
   *
   * @var array<string, array<string, resource>>
   */
  private static array $zygotes = [];

  /**
   * Number of jobs that a fork ran, and that a new php process ran.
   */
  public static array $count = ['fork' => 0, 'php' => 0];

  private const DEFINE = "    define('PHPUNIT_COMPOSER_INSTALL', \$__phpunit_composerAutoload);\n";

  public static function run(Job $job): Result {
    return self::runner()->run($job);
  }

  public static function set(JobRunner $runner): void {
    self::$runner = $runner;
    self::$replaced = TRUE;
  }

  public static function runTestJob(Job $job, string $processResultFile, Test $test, ?string $processResultNonce = NULL): void {
    $code = $job->code();
    if (self::$replaced || $job->hasInput() || $job->hasArguments() || $job->requiresXdebug() || $job->hasEnvironmentVariables()
      || CodeCoverage::instance()->isActive() || !str_contains($code, self::DEFINE) || !str_starts_with($code, '<?php declare(strict_types=1);')) {
      self::$count['php']++;
      self::runner()->runTestJob($job, $processResultFile, $test, $processResultNonce);
      return;
    }
    self::$count['fork']++;
    // The zygote has run the bootstrap file, which defines the constant.
    $code = str_replace(self::DEFINE, "    defined('PHPUNIT_COMPOSER_INSTALL') || define('PHPUNIT_COMPOSER_INSTALL', \$__phpunit_composerAutoload);\n", $code);
    $code = substr($code, strlen('<?php '));

    $zygote = self::zygote($job, $code);
    Facade::emitter()->childProcessStarted();
    $base = tempnam(sys_get_temp_dir(), 'forkrunner_');
    $message = serialize(['code' => $code, 'base' => $base, 'env' => getenv(), 'cwd' => getcwd(), 'umask' => umask()]);
    fwrite($zygote['in'], strlen($message) . "\n" . $message);
    [$stdout, $stderr] = self::collect($zygote);
    @unlink($base);

    // From here on this is JobRunner::runTestJob().
    $result = '';
    if (is_file($processResultFile)) {
      $result = file_get_contents($processResultFile);
      @unlink($processResultFile);
    }
    self::processor()->process($test, $result, $stderr, $processResultNonce);
    Facade::emitter()->childProcessFinished($stdout, $stderr);
  }

  /**
   * Reads what the child prints until the zygote says that the child ended.
   *
   * Zygote and children share two pipes. Only one child lives at a time, so all
   * that is in the pipes at the end belongs to it.
   *
   * @return array{string, string}
   */
  private static function collect(array $zygote): array {
    $text = ['stdout' => '', 'stderr' => ''];
    $done = FALSE;
    do {
      $read = array_intersect_key($zygote, $done ? $text : $text + ['out' => 1]);
      $write = $except = NULL;
      if (!stream_select($read, $write, $except, $done ? 0 : NULL)) {
        break;
      }
      foreach ($read as $name => $stream) {
        if ($name === 'out') {
          $answer = fgets($stream);
          if ($answer === FALSE || !str_starts_with($answer, 'done ')) {
            throw new PhpProcessException('The fork runner process ended unexpectedly: ' . stream_get_contents($zygote['stderr']));
          }
          $done = TRUE;
        }
        else {
          $text[$name] .= $chunk = (string) fread($stream, 65536);
          if ($chunk === '' && feof($stream)) {
            throw new PhpProcessException('The fork runner process closed its ' . $name);
          }
        }
      }
    } while (TRUE);
    return array_values($text);
  }

  private static function zygote(Job $job, string $code): array {
    // Let PHPUnit build the command line: it forwards the -d options.
    $command = (fn (): array => $this->buildCommand($job, NULL))->call(self::runner());
    $key = serialize($command);
    if (isset(self::$zygotes[$key])) {
      return self::$zygotes[$key];
    }
    if (getenv('FORKRUNNER_OPCACHE') !== '0') {
      // The zygote owns the shared memory of OPcache and its forks share it, as
      // the prototype process of FreeUnit and the master of FPM do. Every
      // include checks the timestamp, because tests write PHP files.
      array_push($command, '-d', 'opcache.enable_cli=1', '-d', 'opcache.revalidate_freq=0', '-d', 'opcache.validate_timestamps=1',
        '-d', 'opcache.memory_consumption=256', '-d', 'opcache.interned_strings_buffer=32', '-d', 'opcache.max_accelerated_files=30000');
    }
    foreach (array_filter(explode(' ', (string) getenv('FORKRUNNER_INI'))) as $setting) {
      array_push($command, '-d', $setting);
    }
    $proc = proc_open($command, [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w'], 3 => ['pipe', 'r'], 4 => ['pipe', 'w']], $pipes);
    if (!is_resource($proc)) {
      throw new PhpProcessException('Unable to start the fork runner process');
    }
    // As in a process started by PHPUnit the script comes from standard input,
    // so STDIN, STDOUT and STDERR are not defined and backtraces look alike.
    fwrite($pipes[0], '<?php require ' . var_export(__DIR__ . '/Zygote.php', TRUE) . '; ForkRunner\Zygote::main(); eval(ForkRunner\Zygote::takeCode());');
    fclose($pipes[0]);
    stream_set_blocking($pipes[1], FALSE);
    stream_set_blocking($pipes[2], FALSE);
    return self::$zygotes[$key] = ['proc' => $proc, 'in' => $pipes[3], 'out' => $pipes[4], 'stdout' => $pipes[1], 'stderr' => $pipes[2]];
  }

  private static function processor(): ChildProcessResultProcessor {
    return self::$processor ??= new ChildProcessResultProcessor(Facade::instance(), Facade::emitter(), PassedTests::instance(), CodeCoverage::instance());
  }

  private static function runner(): JobRunner {
    return self::$runner ??= new JobRunner(self::processor());
  }

}

if (getenv('FORKRUNNER_STATS')) {
  register_shutdown_function(static function (): void {
    fprintf(STDERR, "forkrunner: %d jobs in forks, %d in new processes\n", JobRunnerRegistry::$count['fork'], JobRunnerRegistry::$count['php']);
  });
}
