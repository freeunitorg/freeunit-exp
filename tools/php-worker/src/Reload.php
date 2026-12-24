<?php

namespace FreeUnit\Worker;

/**
 * Hot reload for development: an edit is visible in the next request.
 *
 * PHP cannot load a class twice, so the request that finds a changed file is
 * answered with 307 to the same URL and the process ends. The next one starts
 * with the new code. It reads all these files for each request, so never use it
 * in production.
 */
final class Reload extends Part {

  /** @var array<string, string>  Loaded PHP files outside of vendor. */
  private array $loaded = [];

  /** @var array<string, string>  Files under $watch. */
  private array $watched = [];

  private int $known = 0;

  /**
   * @param string $root
   *   The directory of the application.
   * @param string[] $watch
   *   Files and directories in it that PHP does not load on every request:
   *   templates, configuration, translations.
   */
  public function __construct(private string $root, private array $watch = []) {
    $this->root = realpath($root) . '/';
  }

  public function boot(Loop $loop): void {
    $this->after($loop);
    $this->watched = $this->scan();
  }

  public function after(Loop $loop): void {
    $files = get_included_files();
    for ($n = count($files); $this->known < $n; $this->known++) {
      $file = $files[$this->known];
      if (str_starts_with($file, $this->root) && !str_contains($file, '/vendor/')) {
        $this->loaded[$file] = $this->sum($file);
      }
    }
  }

  public function before(Loop $loop): bool {
    clearstatcache();
    $changed = [];
    foreach ($this->loaded as $file => $sum) {
      if ($this->sum($file) !== $sum) {
        $changed[$file] = TRUE;
      }
    }
    $now = $this->scan();
    $changed += array_diff_assoc($now, $this->watched) + array_diff_key($this->watched, $now);
    if (!$changed) {
      return TRUE;
    }
    foreach ($changed as $file => $_) {
      function_exists('opcache_invalidate') && opcache_invalidate($file, TRUE);
    }
    $loop->leave = 'changed ' . substr(array_key_first($changed), strlen($this->root));
    http_response_code(307);
    header('Cache-Control: no-store');
    header('Location: /' . ltrim($_SERVER['REQUEST_URI'], '/'));
    return FALSE;
  }

  /** @return array<string, string> */
  private function scan(): array {
    $found = [];
    foreach ($this->watch as $path) {
      $path = $this->root . $path;
      $files = is_dir($path)
        ? new \RecursiveIteratorIterator(new \RecursiveDirectoryIterator($path, \FilesystemIterator::SKIP_DOTS))
        : (is_file($path) ? [$path] : []);
      foreach ($files as $file) {
        $found[(string) $file] = $this->sum((string) $file);
      }
    }
    return $found;
  }

  private function sum(string $file): string {
    return is_file($file) ? hash_file('xxh128', $file) : '';
  }

}
