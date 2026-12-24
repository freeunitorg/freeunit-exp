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
        $record = $read($source) + ['error' => NULL];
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
   * @return array{time: ?int, data: ?array, error: ?string}
   *   The last good data and its time, and the error of the last attempt.
   */
  public function get(string $name): array {
    return $this->keyValue->get('freeunit')->get($name, []) + ['time' => NULL, 'data' => NULL, 'error' => NULL];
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
      'data' => array_intersect_key($data, array_flip(['latest_release', 'next_release', 'milestones'])),
    ];
  }

}
