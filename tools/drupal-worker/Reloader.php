<?php

/**
 * Development hot reload for a Drupal 12 worker (FreeUnit "worker": true).
 *
 * before() runs at the start of a request, so the request that follows an edit
 * never sees old code.  It decides one of three things:
 *   - a loaded PHP file changed: the process must go (a class cannot be
 *     declared twice).  before() returns LEAVE, the worker answers 307 to the
 *     same URL and leaves its loop; the router forks a fresh process.
 *   - only Twig or YAML changed: the caches are fixed in place.
 *   - nothing changed: go on.
 * Never use it in production: it stats every loaded file on every request.
 */
final class Reloader {

  const GO = 0;
  const LEAVE = 1;

  /** Loaded PHP files, path => fingerprint. */
  private array $php = [];
  /** Every file under the custom roots, path => fingerprint. */
  private array $custom = [];
  /** Custom PHP file => hash of what Drupal discovers in it. */
  private array $sig = [];
  /** Template files in use, path => fingerprint. */
  private array $twig = [];
  private int $known = 0;
  private int $since;
  /** File with $custom and $sig for the next process. */
  private string $state;
  /** What the process that left has not rebuilt, as the keys of an array. */
  private array $pending = [];
  public array $log = [];

  /**
   * @param string $mode
   *   "all": watch every loaded PHP file.  "custom": not core/ and vendor/.
   */
  public function __construct(private string $root, private object $loader, private string $mode = 'all', private array $customRoots = ['modules', 'themes', 'profiles']) {
    $this->since = time();
    $this->state = sys_get_temp_dir() . '/drupal-reloader-' . posix_geteuid() . '-' . hash('xxh32', $root) . '.json';
    if (is_file($this->state) && fileowner($this->state) === posix_geteuid()
      && is_array($old = json_decode((string) file_get_contents($this->state), TRUE))) {
      // What the last process knew: a file can change while no process runs.
      ['custom' => $this->custom, 'sig' => $this->sig] = $old;
      $this->pending = $old['ops'] ?? [];
      return;
    }
    $this->custom = $this->scan();
    foreach ($this->custom as $f => $_) {
      if ($this->isPhp($f)) {
        $this->sig[$f] = $this->signature($f);
      }
    }
    $this->save();
  }

  private function save(): void {
    $tmp = tempnam(dirname($this->state), 'drupal-reloader');
    file_put_contents($tmp, json_encode(['custom' => $this->custom, 'sig' => $this->sig, 'ops' => $this->pending]));
    rename($tmp, $this->state);
  }

  public function before(\Drupal\Core\DrupalKernel $kernel): int {
    $this->since = time();
    [$leave, $ops] = $this->decide();
    if ($leave) {
      return self::LEAVE;
    }
    if ($ops) {
      $this->boot($kernel, isset($ops['container']));
      $this->rebuild($kernel, array_keys($ops));
    }
    $this->start($kernel, FALSE);
    // Late, in the normal flow: "twig" needs services that need a request.
    $kernel->getContainer()->get('event_dispatcher')->addListener('kernel.request', function () {
      $twig = \Drupal::service('twig');
      $twig->setLoader(new ReloaderTwigLoader($twig->getLoader(), array_map(fn ($d) => "$this->root/$d/", $this->customRoots)));
    }, -10000);
    return self::GO;
  }

  /**
   * Finds what changed and saves the state for the next process.
   *
   * The state needs no lock. A process reads it only when it starts, and one
   * that saves an edit as seen has either rebuilt for it or left its own $ops.
   *
   * @return array{bool, array}
   *   Whether the process must end, and what to rebuild.
   */
  private function decide(): array {
    [$leave, $ops, $changed] = $this->check();
    foreach ($changed as $f) {
      // Not only the timestamp: two edits in one second look the same to
      // OPcache when opcache.file_update_protection is 0.
      if ($this->isPhp($f) && function_exists('opcache_invalidate')) {
        opcache_invalidate($f, TRUE);
      }
    }
    $ops += $this->pending;
    $this->pending = $leave ? $ops : [];
    if ($changed || $ops) {
      $this->save();
    }
    return [$leave, $ops];
  }

  /** The answer of the request that found the old code: the same URL again. */
  public function redirect(): void {
    http_response_code(307);
    header('Cache-Control: no-store');
    header('Location: /' . ltrim($_SERVER['REQUEST_URI'], '/'));
  }

  /** Runs after each request, before the container is reset. */
  public function after(): void {
    $files = get_included_files();
    for ($n = count($files); $this->known < $n; $this->known++) {
      $f = $files[$this->known];
      if (str_contains($f, '/files/php/') || ($this->mode !== 'all' && $this->isShipped($f))) {
        continue;
      }
      $this->php[$f] = $this->fingerprint($f);
    }
    $c = \Drupal::hasContainer() ? \Drupal::getContainer() : NULL;
    if ($c?->initialized('twig')) {
      $loaded = (fn () => $this->loadedTemplates)->bindTo($c->get('twig'), \Twig\Environment::class)();
      foreach ($loaded as $template) {
        $p = $template->getSourceContext()->getPath();
        if ($p !== '' && !isset($this->twig[$p])) {
          $this->twig[$p] = $this->fingerprint($p);
        }
      }
    }
  }

  /** @return array{bool, array, array} */
  private function check(): array {
    $leave = FALSE;
    $ops = $changed = [];
    foreach ($this->php as $f => $old) {
      if ($this->fingerprint($f, $old) !== $old) {
        $leave = TRUE;
        $changed[] = $f;
      }
    }
    foreach ($this->twig as $f => $old) {
      if (($new = $this->fingerprint($f, $old)) !== $old) {
        $this->twig[$f] = $new;
        $ops['render'] = TRUE;
        $changed[] = $f;
      }
    }
    $now = $this->scan();
    foreach (array_diff_assoc($now, $this->custom) + array_diff_key($this->custom, $now) as $f => $_) {
      $new = !isset($this->custom[$f]) || !isset($now[$f]);
      if ($this->isPhp($f)) {
        $sig = isset($now[$f]) ? $this->signature($f) : '';
        if ($sig !== ($this->sig[$f] ?? '')) {
          $ops += ['container' => TRUE, 'plugins' => TRUE, 'router' => TRUE];
        }
        $this->sig[$f] = $sig;
        $changed[] = $f;
        // It can change after the loop over the loaded files.
        // PHP knows a file of a symlinked module by its real path.
        $leave = $leave || isset($this->php[$f]) || isset($this->php[(string) realpath($f)]);
      }
      elseif (str_ends_with($f, '.routing.yml')) {
        $ops['router'] = TRUE;
      }
      elseif (str_ends_with($f, '.services.yml')) {
        $ops['container'] = TRUE;
      }
      elseif (str_ends_with($f, '.info.yml')) {
        $ops += ['info' => TRUE, 'container' => TRUE];
      }
      elseif (str_ends_with($f, '.yml')) {
        // Links, tasks, libraries, breakpoints, layouts, components.
        $ops['plugins'] = TRUE;
      }
      elseif (str_ends_with($f, '.twig')) {
        // A template was added or removed: the theme registry is wrong.
        $ops[$new ? 'registry' : 'render'] = TRUE;
      }
    }
    $this->custom = $now;
    $this->log = array_unique($changed);
    return [$leave, $ops, $this->log];
  }

  /** Boots a kernel that has not served a request yet, or rebuilds a warm one. */
  private function start(\Drupal\Core\DrupalKernel $kernel, bool $rebuild): void {
    if (!$kernel->getContainer()) {
      $kernel::bootEnvironment();
      $site = $kernel::findSitePath(\Symfony\Component\HttpFoundation\Request::createFromGlobals());
      \Drupal\Core\Site\Settings::initialize($this->root, $site, $this->loader);
      $kernel->setSitePath($site);
      if ($rebuild) {
        $kernel->invalidateContainer();
      }
      $kernel->boot();
    }
    elseif ($rebuild) {
      $kernel->invalidateContainer();
      $kernel->rebuildContainer();
    }
  }

  private function boot(\Drupal\Core\DrupalKernel $kernel, bool $rebuild): void {
    $this->start($kernel, $rebuild);
    $r = \Symfony\Component\HttpFoundation\Request::createFromGlobals();
    // Many services read the current request in their constructor.
    $r->setSession(new \Symfony\Component\HttpFoundation\Session\Session(new \Symfony\Component\HttpFoundation\Session\Storage\MockArraySessionStorage()));
    $kernel->getContainer()->get('request_stack')->push($r);
    $kernel->loadLegacyIncludes();
    $kernel->getContainer()->get('module_handler')->loadAll();
  }

  private function rebuild(\Drupal\Core\DrupalKernel $kernel, array $ops): void {
    $c = $kernel->getContainer();
    foreach ($ops as $op) {
      match ($op) {
        'info' => [$c->get('extension.list.module')->reset(), $c->get('extension.list.theme')->reset()],
        'plugins' => [
          $c->get('plugin.cache_clearer')->clearCachedDefinitions(),
          $c->get('plugin.manager.menu.link')->rebuild(),
          \Drupal\Core\Cache\Cache::invalidateTags(['library_info']),
        ],
        'router' => $c->get('router.builder')->rebuild(),
        'registry' => $c->get('theme.registry')->reset(),
        default => NULL,
      };
    }
    \Drupal\Core\Cache\Cache::invalidateTags(['rendered', 'http_response', 'route_match']);
    // The request must not see services that the rebuild has created.
    drupal_static_reset();
    $c->get('request_stack')->pop();
    $c->reset();
    $c->set('kernel', $kernel);
    $c->set('class_loader', $this->loader);
  }

  private function isPhp(string $f): bool {
    return (bool) preg_match('/\.(php|module|inc|theme|install|profile|engine)$/', $f);
  }

  private function isShipped(string $f): bool {
    return str_starts_with($f, $this->root . '/core/') || str_contains($f, '/vendor/');
  }

  /**
   * Identifies the content of a file without reading it, when that is safe.
   *
   * PHP sees modification times in whole seconds, so a file that changed just
   * now can change again and look the same. Such a file is hashed, now and in
   * each later comparison.
   *
   * @param string|null $old
   *   The fingerprint to compare with, or NULL to record a loaded file.
   */
  private function fingerprint(string $f, ?string $old = NULL): string {
    $s = @stat($f);
    if (!$s) {
      return '-';
    }
    if ($old === NULL && $s['mtime'] >= $this->since) {
      // Changed after the request started: perhaps after PHP read it. This
      // never compares equal, so the next request looks at the file again.
      return '?';
    }
    $fp = $s['mtime'] . ':' . $s['size'] . ':' . $s['ino'];
    if ($s['mtime'] >= time() - 2 || str_contains((string) $old, '#')) {
      $fp .= '#' . hash_file('xxh128', $f);
    }
    return $fp;
  }

  /** @return array<string, string> */
  private function scan(): array {
    $out = [];
    foreach ($this->customRoots as $d) {
      if (!is_dir("$this->root/$d")) {
        continue;
      }
      $it = new RecursiveIteratorIterator(new RecursiveCallbackFilterIterator(
        new RecursiveDirectoryIterator("$this->root/$d", FilesystemIterator::SKIP_DOTS | FilesystemIterator::FOLLOW_SYMLINKS),
        static fn ($f, $k, $i) => $i->hasChildren() ? !in_array($f->getFilename(), ['node_modules', 'tests', '.git', 'contrib'], TRUE) : TRUE));
      foreach ($it as $f) {
        if (preg_match('/\.(php|module|inc|theme|install|profile|engine|yml|twig)$/', $f->getFilename())) {
          $path = $f->getPathname();
          $out[$path] = $this->fingerprint($path, $this->custom[$path] ?? '');
        }
      }
    }
    return $out;
  }

  /**
   * What Drupal's discovery reads from a PHP file: names of functions and
   * classes, attributes, constructor parameters.  A body edit keeps it.
   */
  private function signature(string $f): string {
    $src = (string) @file_get_contents($f);
    $out = [];
    $t = PhpToken::tokenize($src);
    for ($i = 0, $n = count($t); $i < $n; $i++) {
      if ($t[$i]->id === T_ATTRIBUTE) {
        for ($d = 1, $s = '#['; $d && ++$i < $n;) {
          $x = $t[$i]->text;
          $d += ($x === '[' || $x === '#[') <=> ($x === ']');
          $s .= $x;
        }
        $out[] = $s;
      }
      elseif (in_array($t[$i]->id, [T_FUNCTION, T_CLASS, T_INTERFACE, T_TRAIT, T_ENUM], TRUE)) {
        $s = '';
        while (++$i < $n && !in_array($t[$i]->text, ['{', ';'], TRUE)) {
          if ($t[$i]->id !== T_WHITESPACE) {
            $s .= $t[$i]->text . ' ';
          }
        }
        $out[] = $s;
      }
    }
    return hash('xxh128', implode("\n", $out));
  }

}

/** Puts the state of a custom template into its cache key: an edit makes a new class. */
if (interface_exists(\Twig\Loader\LoaderInterface::class)) {
  final class ReloaderTwigLoader implements \Twig\Loader\LoaderInterface {

    public function __construct(private \Twig\Loader\LoaderInterface $inner, private array $dirs) {}

    public function getSourceContext(string $name): \Twig\Source {
      return $this->inner->getSourceContext($name);
    }

    public function getCacheKey(string $name): string {
      $key = $this->inner->getCacheKey($name);
      $path = $this->inner->getSourceContext($name)->getPath();
      $path = $path === '' ? '' : (string) realpath($path);
      foreach ($this->dirs as $dir) {
        if (str_starts_with($path, $dir)) {
          return $key . '@' . hash_file('xxh128', $path);
        }
      }
      return $key;
    }

    public function isFresh(string $name, int $time): bool {
      return $this->inner->isFresh($name, $time);
    }

    public function exists(string $name): bool {
      return $this->inner->exists($name);
    }

  }
}
