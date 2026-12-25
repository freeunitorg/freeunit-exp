<?php

declare(strict_types=1);

namespace Drupal\freeunit;

use Drupal\Core\Cache\CacheTagsInvalidatorInterface;
use Drupal\Core\KeyValueStore\KeyValueFactoryInterface;
use Drupal\Core\Site\Settings;
use GuzzleHttp\ClientInterface;

/**
 * Fetches the data of the panels and keeps the last good copy.
 *
 * Only this class talks to the outside. A page shows the kept copy.
 */
class Collector {

  /**
   * The cache tag of everything that shows collected data.
   */
  public const string TAG = 'freeunit_data';

  public function __construct(
    protected KeyValueFactoryInterface $keyValue,
    protected CacheTagsInvalidatorInterface $tags,
    protected StatusReader $reader,
    protected ClientInterface $http,
  ) {}

  /**
   * Fetches every source that is set in settings.php.
   *
   * @return array<string, ?string>
   *   For each source its error, or NULL if it was read.
   */
  public function collect(): array {
    $sources = [
      'status' => fn (string $source): array => $this->reader->read($source),
      'project' => fn (string $source): array => $this->project($source),
    ];
    $result = [];
    foreach ($sources as $name => $read) {
      $source = Settings::get("freeunit_$name");
      if (!$source) {
        $this->keyValue->get('freeunit')->delete($name);
        continue;
      }
      try {
        $record = $this->compare($name, $read($source)) + ['error' => NULL];
      }
      catch (\Exception $e) {
        $record = ['error' => $e->getMessage()] + $this->get($name);
      }
      $this->keyValue->get('freeunit')->set($name, $record);
      $result[$name] = $record['error'];
    }
    $this->tags->invalidateTags([self::TAG]);
    return $result;
  }

  /**
   * Returns the kept copy of a source.
   *
   * @return array{time: ?int, data: ?array, error: ?string, rate: ?float, items: array, done: array}
   *   The last good data and its time, the error of the last attempt, and what
   *   compare() found.
   */
  public function get(string $name): array {
    return $this->keyValue->get('freeunit')->get($name, []) + [
      'time' => NULL,
      'data' => NULL,
      'error' => NULL,
      'rate' => NULL,
      'items' => [],
      'done' => [],
    ];
  }

  /**
   * Adds what changed since the kept copy. The sources tell only what is.
   *
   * - rate: requests per minute, NULL if unknown.
   * - items: the state of every open item by its number, and since when. The
   *   time is NULL for what was there at the first look.
   * - done: when the count of finished items grew, and by how many; one day.
   */
  protected function compare(string $name, array $record): array {
    $old = $this->get($name);
    if ($name === 'status') {
      $seconds = $record['time'] - $old['time'];
      $requests = ($record['data']['requests']['total'] ?? 0) - ($old['data']['requests']['total'] ?? 0);
      // The same file again says nothing new. A smaller total is a restart.
      $record['rate'] = match (TRUE) {
        $old['time'] === NULL || $requests < 0 => NULL,
        $seconds <= 0 => $old['rate'],
        default => $requests * 60 / $seconds,
      };
      return $record;
    }

    $record['items'] = [];
    foreach ($record['data']['milestones'] ?? [] as $milestone) {
      foreach ($milestone['open'] ?? [] as $item) {
        $state = ($item['type'] ?? '') . (empty($item['draft']) ? '' : ' draft');
        $before = $old['items'][$item['number'] ?? 0] ?? NULL;
        $record['items'][$item['number'] ?? 0] = $before && $before['state'] === $state
          ? $before
          : ['state' => $state, 'since' => $old['items'] ? $record['time'] : NULL];
      }
    }
    $record['done'] = array_values(array_filter(
      $old['done'],
      static fn (array $done): bool => $done['time'] > $record['time'] - 86400,
    ));
    $next = $record['data']['next_release'];
    $last = $old['data']['next_release'] ?? [];
    $more = ($next['closed_items'] ?? 0) - ($last['closed_items'] ?? 0);
    if ($last && ($last['milestone'] ?? NULL) === ($next['milestone'] ?? NULL)) {
      if ($more > 0) {
        $record['done'][] = ['time' => $record['time'], 'count' => $more];
      }
    }
    else {
      $record['done'] = [];
    }
    return $record;
  }

  /**
   * Reads the public state of the FreeUnit project.
   *
   * @see https://andypost.github.io/freeunit-model/state/
   */
  protected function project(string $source): array {
    $body = str_starts_with($source, 'https://')
      ? (string) $this->http->request('GET', $source, ['timeout' => 10])->getBody()
      : (string) @file_get_contents($source);
    $data = json_decode($body, TRUE);
    if (($data['version'] ?? NULL) !== 1 || !is_array($data['next_release'] ?? NULL)) {
      throw new \RuntimeException('This is not the project state, version 1.');
    }
    return [
      'time' => strtotime($data['generated_at'] ?? '') ?: NULL,
      'data' => array_intersect_key($data, array_flip(['latest_release', 'next_release', 'milestones', 'stale_after'])),
    ];
  }

}
