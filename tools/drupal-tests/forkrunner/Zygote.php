<?php

declare(strict_types=1);

namespace ForkRunner;

/**
 * The warm process: loads classes, forks one child per test, never runs a test.
 *
 * State that a test may see and that differs from a new php process:
 * - classes are declared already (never one whose loading reports anything);
 * - OPcache is on.
 * No object, static or global that comes from a test ever lives here.
 */
final class Zygote {

  private static mixed $in;
  private static mixed $out;
  private static string $code = '';
  private static bool $booted = FALSE;

  /**
   * Names that were looked at: TRUE if loaded here, FALSE if never to be loaded.
   */
  private static array $seen = [];

  /**
   * Serves jobs. Returns in the child only; the caller evaluates the code.
   */
  public static function main(): void {
    self::$in = fopen('php://fd/3', 'r');
    self::$out = fopen('php://fd/4', 'w');
    while (($length = fgets(self::$in)) !== FALSE) {
      $job = unserialize(stream_get_contents(self::$in, (int) $length));
      self::environment($job);
      if (!self::$booted) {
        self::$booted = TRUE;
        self::bootstrap($job['code']);
      }
      $pid = pcntl_fork();
      if ($pid === 0) {
        self::child($job);
        return;
      }
      if ($pid < 0) {
        exit(1);
      }
      pcntl_waitpid($pid, $status);
      fwrite(self::$out, "done $status\n");
      // PHPUnit handles the result meanwhile.
      if (getenv('FORKRUNNER_LEARN') !== '0') {
        self::learn($job['base'] . '.classes');
      }
    }
    exit(0);
  }

  /**
   * Hands over the code of the test and forgets it.
   */
  public static function takeCode(): string {
    [$code, self::$code] = [self::$code, ''];
    return $code;
  }

  /**
   * Gives this process the environment that PHPUnit has at this moment.
   */
  private static function environment(array $job): void {
    foreach (array_diff_key(getenv(), $job['env']) as $name => $value) {
      putenv($name);
      unset($_SERVER[$name], $_ENV[$name]);
    }
    foreach ($job['env'] as $name => $value) {
      putenv("$name=$value");
      $_SERVER[$name] = $value;
      if (str_contains((string) ini_get('variables_order'), 'E')) {
        $_ENV[$name] = $value;
      }
    }
    chdir($job['cwd']);
    umask($job['umask']);
  }

  /**
   * Does the part of PHPUnit's template that is the same for each test.
   */
  private static function bootstrap(string $code): void {
    $value = static function (string $pattern) use ($code): ?string {
      // PHPUnit pastes a path as ''.'path'.''.
      return preg_match($pattern, $code, $m) ? stripcslashes($m[1]) : NULL;
    };
    $autoload = $value("/^\\\$__phpunit_composerAutoload = '(.*)';\$/m");
    $configuration = $value("/^ConfigurationRegistry::loadFrom\\(''\\.'(.*)'\\.''\\);\$/m");
    if (!$autoload || !$configuration) {
      file_put_contents('php://stderr', "forkrunner: this version of PHPUnit has another template, nothing is preloaded\n");
      return;
    }
    ini_set('display_errors', 'stderr');
    require_once $autoload;
    \PHPUnit\TextUI\Configuration\Registry::loadFrom($configuration);
    $configuration = \PHPUnit\TextUI\Configuration\Registry::get();
    (new \PHPUnit\TextUI\Configuration\PhpHandler())->handle($configuration->php());
    if ($configuration->hasBootstrap()) {
      require_once $configuration->bootstrap();
    }
  }

  /**
   * Turns the fork into what a new php process would be.
   */
  private static function child(array $job): void {
    fclose(self::$in);
    fclose(self::$out);
    // What fork() copies and a new process would have for itself.
    mt_srand();
    clearstatcache(TRUE);
    $_SERVER['REQUEST_TIME_FLOAT'] = microtime(TRUE);
    $_SERVER['REQUEST_TIME'] = time();
    if (getenv('FORKRUNNER_LEARN') !== '0') {
      $known = array_flip(self::declared());
      $file = $job['base'] . '.classes';
      register_shutdown_function(static function () use ($known, $file): void {
        file_put_contents($file, implode("\n", array_keys(array_diff_key(array_flip(self::declared()), $known))));
      });
    }
    self::$code = $job['code'];
  }

  private static function declared(): array {
    return array_merge(get_declared_interfaces(), get_declared_traits(), get_declared_classes());
  }

  /**
   * Loads the classes that the last test loaded, for the tests to come.
   */
  private static function learn(string $file): void {
    $names = is_file($file) ? explode("\n", (string) file_get_contents($file)) : [];
    @unlink($file);
    $names = array_values(array_filter($names, static fn (string $name): bool => $name !== '' && !isset(self::$seen[$name]) && self::eligible($name)));
    if (!$names) {
      return;
    }
    // Loading a deprecated class, or a class that DebugClassLoader objects to,
    // reports a deprecation that belongs to the test. Find such classes in
    // a fork that is thrown away, and leave them to the tests.
    $probe = "$file.probe";
    if (($pid = pcntl_fork()) === 0) {
      $clean = [];
      foreach ($names as $name) {
        if (self::load($name)) {
          $clean[] = $name;
        }
      }
      file_put_contents($probe, implode("\n", $clean));
      posix_kill(posix_getpid(), SIGKILL);
    }
    pcntl_waitpid($pid, $status);
    $clean = is_file($probe) ? array_flip(explode("\n", (string) file_get_contents($probe))) : [];
    @unlink($probe);
    foreach ($names as $name) {
      self::$seen[$name] = isset($clean[$name]) && self::load($name);
    }
  }

  /**
   * Loads a class. FALSE if that failed or if anything was reported.
   */
  private static function load(string $name): bool {
    $quiet = TRUE;
    set_error_handler(static function () use (&$quiet): bool {
      $quiet = FALSE;
      return TRUE;
    });
    try {
      return (class_exists($name) || interface_exists($name) || trait_exists($name)) && $quiet;
    }
    catch (\Throwable) {
      return FALSE;
    }
    finally {
      restore_error_handler();
    }
  }

  /**
   * Only classes that an autoloader finds in a file made of declarations.
   */
  private static function eligible(string $name): bool {
    if (str_contains($name, "\0") || str_starts_with($name, __NAMESPACE__ . '\\')) {
      return FALSE;
    }
    // Test classes, their fixtures and generated classes stay in the child.
    return !preg_match('/^(Mock|TestStub|Double|__)|Test$|\\\\Fixtures?\\\\/', $name)
      && (bool) preg_match('/^(Drupal|Symfony|Twig|Doctrine|GuzzleHttp|Psr|PHPUnit|SebastianBergmann|Behat|Prophecy|DeepCopy|Masterminds|Egulias|org\\\\bovigo|Laminas|Composer|Ramsey|Asm89)\\\\/', $name);
  }

}
