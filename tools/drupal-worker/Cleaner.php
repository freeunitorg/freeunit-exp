<?php

/**
 * Makes one warm Drupal 12 kernel behave like a new PHP request each time.
 *
 * Use, inside the loop of a FreeUnit worker script (see worker.php):
 *   $kernel = $cleaner->begin($request);   // before the kernel handles it
 *   $go = $cleaner->end();                 // after terminate(); FALSE = leave
 */

use Composer\Autoload\ClassLoader;
use Drupal\Component\FileCache\FileCache;
use Drupal\Component\FileCache\FileCacheFactory;
use Drupal\Core\Cache\DatabaseBackend;
use Drupal\Core\Database\Connection;
use Drupal\Core\Database\Database;
use Drupal\Core\DrupalKernel;
use Drupal\Core\Site\Settings;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpKernel\Exception\BadRequestHttpException;

final class Cleaner {

  /**
   * Static properties that must survive; everything else in Drupal\ is reset.
   */
  private array $keep = [
    'Drupal::container' => 1,
    Settings::class . '::instance' => 1,
    Database::class . '::databaseInfo' => 1,
    DrupalKernel::class . '::isEnvironmentInitialized' => 1,
    FileCacheFactory::class . '::configuration' => 1,
    FileCacheFactory::class . '::prefix' => 1,
    // Checked against the file's mtime on every read.
    FileCache::class . '::cached' => 1,
  ];

  /** Why the process must be replaced, or NULL. */
  public ?string $recycle = NULL;

  private DrupalKernel $kernel;
  private array $statics = [];
  private int $classesSeen = 0;
  private ?string $cid = NULL;
  private string $stamp = '';
  private float $started = 0;
  private array $files = [];
  private array $env = [];
  private array $globals = [];
  private \Closure $kernelCall;
  private \Closure $containerCall;

  /**
   * @param \Closure $factory
   *   Returns a new DrupalKernel.
   * @param string[] $namespaces
   *   Class prefixes whose static properties go back to their declared value.
   * @param float $maxMemory
   *   Part of memory_limit after which the process is replaced.
   */
  public function __construct(
    private \Closure $factory,
    private ClassLoader $loader,
    private string $root,
    private array $namespaces = ['Drupal\\', 'Drupal'],
    private float $maxMemory = 0.5,
    array $keep = [],
  ) {
    $this->keep += array_fill_keys($keep, 1);
    $this->kernel = $factory();
    // Protected members of the kernel and the container have no public way in.
    $this->kernelCall = \Closure::bind(fn($k, $m, ...$a) => $k->$m(...$a), NULL, DrupalKernel::class);
    $this->containerCall = \Closure::bind(function ($c) {
      // As reset(), which unserializes every definition to look for synthetic
      // services: about 1 ms. They are set by hand, so they cannot be rebuilt.
      static $keep = [];
      $keep = $keep ?: array_filter($c->serviceDefinitions, fn($d) => is_string($d) ? str_contains($d, '"synthetic";b:1') : !empty($d['synthetic'])) + ['request_stack' => 1];
      $c->services = array_intersect_key($c->services, $keep);
      $c->privateServices = [];
      // Container::get() clears this for \Exception only: after a \TypeError in
      // a constructor the service would be "circular" for ever.
      $c->loading = [];
    }, NULL, \Drupal\Component\DependencyInjection\Container::class);
    // Now, not in the first request: that one may change the values itself
    // (cron calls set_time_limit(240)). bootEnvironment() runs only once.
    DrupalKernel::bootEnvironment($root);
    $this->env = [
      'ini' => ini_get_all(NULL, FALSE),
      'locale' => setlocale(LC_ALL, 0),
      'tz' => date_default_timezone_get(),
      'umask' => umask(),
      'error' => get_error_handler(),
    ];
    $this->globals = array_fill_keys(array_keys($GLOBALS), 1)
      + array_fill_keys(['_GET', '_POST', '_COOKIE', '_FILES', '_SERVER', '_REQUEST', '_ENV', '_SESSION', 'argv', 'argc'], 1);
  }

  /**
   * Prepares the kernel for a request.
   *
   * @throws \Symfony\Component\HttpKernel\Exception\BadRequestHttpException
   *   As DrupalKernel::initializeSettings(): the host is not trusted.
   */
  public function begin(Request $request): DrupalKernel {
    if ($this->cid === NULL) {
      // The first request boots the kernel; handle() does all the checks.
      $this->started = microtime(TRUE);
      $this->refreshSettings();
      return $this->kernel;
    }
    if ($why = $this->stale()) {
      $this->reboot($why);
      return $this->kernel;
    }
    // The kernel reads settings.php and checks the host only when it boots. So
    // do it here: settings.php often looks at $_SERVER (host, REMOTE_ADDR as a
    // trusted proxy), and trusted_host_patterns must be tested each time.
    Request::setTrustedHosts([]);
    try {
      ($this->kernelCall)($this->kernel, 'initializeSettings', $request);
    }
    catch (\LogicException) {
      // setSitePath(): this host belongs to another site of a multisite.
      $this->reboot('other site path');
    }
    return $this->kernel;
  }

  /**
   * Cleans up after a request.
   *
   * @param bool $failed
   *   TRUE when an exception left the kernel: its state is not known.
   *
   * @return bool
   *   FALSE when the worker loop must end, so that Unit starts a new process.
   */
  public function end(bool $failed = FALSE): bool {
    if ($failed) {
      $this->recycle ??= 'exception out of the kernel';
    }
    if (!$this->kernel->getContainer()) {
      // Never booted (redirect to the installer, refused host).
      return $this->recycle === NULL;
    }
    $this->shutdownFunctions();
    $this->kernelState();
    $this->staticProperties();
    $this->environment();
    // A container and its services are one big cycle, so each request leaves
    // garbage. Collect it here, before PHP does it in the middle of a page.
    if (($gc = gc_status())['roots'] >= $gc['threshold'] / 2) {
      gc_collect_cycles();
    }
    if ($this->cid === NULL) {
      $this->baseline();
    }
    $limit = ini_parse_quantity(ini_get('memory_limit'));
    if ($limit > 0 && memory_get_usage() > $limit * $this->maxMemory) {
      $this->recycle ??= 'memory';
    }
    return $this->recycle === NULL;
  }

  /**
   * Runs what a classic request runs when PHP shuts down.
   *
   * Without this DatabaseLockBackend::releaseAll() never runs, and the list
   * holds every lock service, with its connection, that was ever created.
   */
  private function shutdownFunctions(): void {
    if (class_exists(\GuzzleHttp\Promise\Utils::class, FALSE)) {
      \GuzzleHttp\Promise\Utils::queue()->run();
    }
    $list = &drupal_register_shutdown_function();
    if ($list) {
      _drupal_shutdown_function();
      // Not an empty list: core would then register its PHP shutdown function
      // again for every request. And core adds this callback only once.
      $list = [['callback' => [Database::class, 'commitAllOnShutdown'], 'arguments' => [TRUE]]];
    }
  }

  private function kernelState(): void {
    $container = $this->kernel->getContainer();
    // Loaded only after the page cache has missed, see DrupalKernel::preHandle().
    if (function_exists('batch_get')) {
      $batch = &batch_get();
      $batch = [];
    }
    // This name skips a deprecation message that costs two cache calls.
    drupal_static_reset('clear_all_skip_deprecation');
    $stack = $container->get('request_stack');
    while ($stack->pop()) {
    }
    if (!$container instanceof \Drupal\Component\DependencyInjection\Container) {
      // A ContainerBuilder: the definition could not be dumped.
      $this->recycle ??= 'container is not a dumped one';
      return;
    }
    ($this->containerCall)($container);
    $this->closeConnections();
  }

  /**
   * Closes the database connections, as PHP does at the end of a request.
   *
   * An open connection gives the next visitor what this one left on it: a
   * transaction that Drupal did not start, SET, locks, temporary tables. To
   * save the time of a new one, use PDO::ATTR_PERSISTENT in settings.php, with
   * the same care as in classic mode.
   */
  private function closeConnections(): void {
    // Its cache backend, see stamp(), holds a connection too.
    $boot = $this->bootstrapContainer();
    \Closure::bind(function () {
      $this->services = $this->privateServices = [];
    }, $boot, \Drupal\Component\DependencyInjection\Container::class)();
    $take = \Closure::bind(function (): array {
      [$all, Database::$connections] = [Database::$connections, []];
      return $all;
    }, NULL, Database::class);
    $close = \Closure::bind(function (Connection $connection): \WeakReference {
      $client = \WeakReference::create($connection->connection);
      // Connection and transaction manager are a cycle, so PHP would call this
      // much later. The second call must not run queries, as SQLite's does.
      $connection->__destruct();
      if (isset($connection->tableDropped)) {
        $connection->tableDropped = FALSE;
      }
      return $client;
    }, NULL, Connection::class);
    foreach ($take() as $key => $targets) {
      foreach ($targets as $target => $connection) {
        $client = $close($connection);
        if ($client->get()) {
          // A statement that is part of a cycle holds it.
          gc_collect_cycles();
          if ($client->get()) {
            $this->recycle ??= "connection $key.$target is still in use";
          }
        }
      }
    }
  }

  /**
   * Puts static properties back to the value in their declaration.
   *
   * A classic request starts with exactly these values, so this also covers
   * contributed classes. "static $x" inside a function is out of reach for PHP
   * code, so the server does it, see unit_reset_statics().
   */
  private function staticProperties(): void {
    $classes = get_declared_classes();
    for ($n = count($classes); $this->classesSeen < $n; $this->classesSeen++) {
      $name = $classes[$this->classesSeen];
      foreach ($this->namespaces as $prefix) {
        if (str_ends_with($prefix, '\\') ? str_starts_with($name, $prefix) : $name === $prefix) {
          foreach ((new \ReflectionClass($name))->getProperties(\ReflectionProperty::IS_STATIC) as $p) {
            // A typed property without a default cannot be made uninitialized.
            if ($p->class === $name && $p->hasDefaultValue() && !isset($this->keep["$name::$p->name"])) {
              $this->statics[] = [$p, $p->getDefaultValue()];
            }
          }
          break;
        }
      }
    }
    foreach ($this->statics as [$property, $value]) {
      $property->setValue(NULL, $value);
    }
    if (function_exists('unit_reset_statics')) {
      // The guard of core that registers its PHP shutdown function only once.
      unit_reset_statics($this->namespaces, ['drupal_register_shutdown_function' => 1]);
    }
  }

  /**
   * Undoes changes of process-wide PHP settings.
   */
  private function environment(): void {
    foreach (array_diff_assoc(ini_get_all(NULL, FALSE), $this->env['ini']) as $name => $value) {
      @ini_set($name, (string) $this->env['ini'][$name]);
    }
    // TimeZoneResolver leaves the zone of the last user. A cached page, or a
    // site without a default zone, would then print times in it.
    date_default_timezone_set($this->env['tz']);
    if (setlocale(LC_ALL, 0) !== $this->env['locale']) {
      setlocale(LC_ALL, $this->env['locale']);
    }
    mb_internal_encoding('utf-8');
    umask($this->env['umask']);
    chdir($this->root);
    // An exception between set_error_handler() and restore_error_handler().
    for ($i = 0; $i < 10 && get_error_handler() !== $this->env['error']; $i++) {
      restore_error_handler();
    }
    libxml_clear_errors();
    libxml_use_internal_errors(FALSE);
    error_clear_last();
    // The rand() of the SQLite driver seeds the generator with a fixed number.
    mt_srand();
    foreach (array_diff_key($GLOBALS, $this->globals) as $name => $value) {
      // Set by preHandle(), or read again with settings.php.
      if (!in_array($name, ['base_url', 'base_path', 'base_root', 'base_secure_url', 'base_insecure_url', 'config'], TRUE)) {
        unset($GLOBALS[$name]);
      }
    }
  }

  /**
   * Remembers which container definition and which settings are in use.
   */
  private function baseline(): void {
    $this->cid = ($this->kernelCall)($this->kernel, 'getContainerCacheKey');
    $this->stamp = $this->stamp();
    if ((float) $this->stamp > $this->started) {
      // Written while we booted, by us or by another process: we cannot tell
      // which definition we hold. This happens once after each cache clear.
      $this->recycle ??= 'container written during boot';
    }
    $prefix = $this->root . '/sites/';
    foreach (get_included_files() as $file) {
      if (str_starts_with($file, $prefix) && !str_contains($file, '/files/')) {
        $this->files[$file] = filemtime($file);
      }
    }
  }

  /**
   * When the cached container definition was written; '' if there is none.
   *
   * Every module or theme change, "drush cr" and update.php deletes this row
   * and writes it again. One read by primary key, no unserialize().
   */
  private function stamp(): string {
    $backend = $this->bootstrapContainer()->get('cache.container');
    if (get_class($backend) === DatabaseBackend::class) {
      return (string) Database::getConnection()->query('SELECT [created] FROM {cache_container} WHERE [cid] = :cid', [':cid' => $this->cid])->fetchField();
    }
    // Another backend (bootstrap_container_definition): slower, same answer.
    return (string) ($backend->get($this->cid)->created ?? '');
  }

  private function bootstrapContainer(): object {
    return \Closure::bind(fn($k) => $k->bootstrapContainer, NULL, DrupalKernel::class)($this->kernel);
  }

  /**
   * Says why the warm kernel cannot serve the next request, or NULL.
   */
  private function stale(): ?string {
    // Not in end(): PHP would remember the old mtime from there.
    clearstatcache();
    foreach ($this->files as $file => $mtime) {
      if (@filemtime($file) !== $mtime) {
        return 'settings changed';
      }
    }
    try {
      return $this->stamp() === $this->stamp ? NULL : 'container changed';
    }
    catch (\Exception) {
      return 'no answer from the database';
    }
  }

  /**
   * Serves this request with a new kernel; the process ends after it.
   *
   * PHP cannot unload code, so a new process has to follow. But this request is
   * already ours, and classic mode would see the change now.
   */
  private function reboot(string $why): void {
    $this->recycle = $why;
    $this->kernel->shutdown();
    foreach (array_keys(Database::getAllConnectionInfo()) as $key) {
      Database::closeConnection(NULL, $key);
      Database::removeConnection($key);
    }
    // Classes that did not exist may exist now.
    \Closure::bind(function ($loader) {
      $loader->missingClasses = [];
    }, NULL, ClassLoader::class)($this->loader);
    $this->refreshSettings();
    $this->kernel = ($this->factory)();
  }

  /**
   * Makes OPcache compare the settings files with the disk.
   *
   * It does so by itself every opcache.revalidate_freq seconds, but it counts
   * from the start of the PHP request, and that is the start of this process.
   */
  private function refreshSettings(): void {
    if (function_exists('opcache_invalidate')) {
      foreach (glob($this->root . '/sites/{,*/}*.php', GLOB_BRACE) as $file) {
        // Without "force" only a changed file is dropped.
        @opcache_invalidate($file);
      }
    }
  }

}
