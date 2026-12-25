<?php

declare(strict_types=1);

namespace Drupal\freeunit;

/**
 * Finds the place of an item in the city from its title.
 *
 * Most titles of FreeUnit begin with what they are about: "fix(router): ...",
 * "tls: ...", "router, conf: ...". The state of the project has no labels.
 */
final readonly class Address {

  /**
   * The words that say what a change does, not where.
   */
  private const array KINDS = [
    'fix' => 'fix',
    'feat' => 'feature',
    'refactor' => 'cleanup',
  ];

  /**
   * Other spellings of a word.
   */
  private const array SAME = [
    'tests' => 'test',
    'node.js' => 'node',
    'wasm-wasi-component' => 'wasm',
    'h1proto' => 'http',
  ];

  /**
   * The quarters and the words that lead to them.
   */
  private const array QUARTERS = [
    'core' => [
      'router', 'controller', 'main', 'port', 'conf', 'log', 'access log',
      'isolation', 'cgroup', 'nncq', 'sendbuf', 'regex', 'schedules', 'time',
      'pods',
    ],
    'http' => ['http', 'h2', 'static', 'websocket'],
    'tls' => ['tls', 'openssl', 'acme'],
    'languages' => [
      'libunit', 'php', 'python', 'node', 'java', 'perl', 'ruby', 'go', 'wasm',
    ],
    'tests' => ['test'],
    'docs' => ['docs'],
    'build' => ['build', 'ci', 'docker', 'release', 'unitctl', 'pkg', 'deps'],
  ];

  /**
   * Constructs an Address.
   *
   * @param string $quarter
   *   A key of QUARTERS, or "other".
   * @param string $kind
   *   One of "fix", "feature", "cleanup", "tests", "docs", "build", "unknown".
   * @param string[] $tags
   *   The words before the colon that name a part of the server.
   */
  private function __construct(
    public string $quarter,
    public string $kind,
    public array $tags,
  ) {}

  /**
   * Reads a title.
   */
  public static function of(string $title): self {
    $words = [];
    if (preg_match('/^([\w .,\/+-]{1,40})(?:\(([^)]*)\))?!?:/', $title, $match)) {
      $words = preg_split('/\s*[,\/]\s*/', strtolower($match[1] . ',' . ($match[2] ?? '')), -1, PREG_SPLIT_NO_EMPTY);
      $words = array_map(static fn (string $word): string => self::SAME[$word] ?? $word, $words);
    }
    elseif (preg_match('/^Fix(es|ed)?\b/i', $title)) {
      $words = ['fix'];
    }

    $quarter = 'other';
    $kind = 'unknown';
    $tags = [];
    foreach ($words as $word) {
      if (isset(self::KINDS[$word])) {
        $kind = self::KINDS[$word];
        continue;
      }
      foreach (self::QUARTERS as $name => $known) {
        if (in_array($word, $known, TRUE)) {
          $quarter = $quarter === 'other' ? $name : $quarter;
          $tags[$word] = $word;
        }
      }
    }
    if ($kind === 'unknown' && in_array($quarter, ['tests', 'docs', 'build'], TRUE)) {
      $kind = $quarter;
    }
    // These two name a whole quarter. "build" is only one part of its quarter.
    unset($tags['test'], $tags['docs']);
    return new self($quarter, $kind, array_values($tags));
  }

  /**
   * Names the quarters in the order in which they stand in a street.
   *
   * @return string[]
   *   The names.
   */
  public static function quarters(): array {
    return [...array_keys(self::QUARTERS), 'other'];
  }

}
