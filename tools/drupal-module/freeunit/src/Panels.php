<?php

declare(strict_types=1);

namespace Drupal\freeunit;

use Drupal\Component\Datetime\TimeInterface;
use Drupal\Core\Datetime\DateFormatterInterface;
use Drupal\Core\KeyValueStore\KeyValueFactoryInterface;
use Drupal\Core\StringTranslation\StringTranslationTrait;
use Drupal\Core\StringTranslation\TranslatableMarkup;
use Drupal\Core\Url;

/**
 * Builds the panels for the blocks and for the report.
 */
class Panels {

  use StringTranslationTrait;

  public function __construct(
    protected Collector $collector,
    protected KeyValueFactoryInterface $keyValue,
    protected DateFormatterInterface $dates,
    protected TimeInterface $time,
  ) {}

  /**
   * The load of the server.
   */
  public function server(): array {
    $build = $this->start('status');
    $data = $this->collector->get('status')['data'];
    if (!$data) {
      return $build;
    }

    $rows = [];
    foreach ($data['applications'] as $name => $app) {
      $running = (int) ($app['processes']['running'] ?? 0);
      $idle = (int) ($app['processes']['idle'] ?? 0);
      $rows[] = [
        (string) $name,
        $running,
        max(0, $running - $idle),
        (int) ($app['processes']['starting'] ?? 0),
        (int) ($app['requests']['active'] ?? 0),
      ];
    }
    $build['applications'] = [
      '#type' => 'table',
      '#header' => [
        $this->t('Application'),
        $this->t('Processes'),
        $this->t('Busy'),
        $this->t('Starting'),
        $this->t('Active requests'),
      ],
      '#rows' => $rows,
      '#empty' => $this->t('The server has no applications.'),
    ];
    $build['totals'] = [
      '#theme' => 'item_list',
      '#items' => [
        $this->t('Requests since the start: @count', ['@count' => (int) ($data['requests']['total'] ?? 0)]),
        $this->t('Connections: @active active, @idle idle, @accepted accepted since the start', [
          '@active' => (int) ($data['connections']['active'] ?? 0),
          '@idle' => (int) ($data['connections']['idle'] ?? 0),
          '@accepted' => (int) ($data['connections']['accepted'] ?? 0),
        ]),
      ],
    ];
    return $build;
  }

  /**
   * The runs that the scheduler of tools/drupal-scheduler recorded.
   */
  public function runs(int $limit = 5): array {
    $rows = [];
    $runs = $this->keyValue->get('freeunit_jobs.runs')->getAll();
    ksort($runs);
    foreach ($runs as $job => $list) {
      foreach (array_slice($list, 0, $limit) as $run) {
        $rows[] = [
          (string) $job,
          $this->dates->format((int) $run['started'], 'short'),
          $run['finished'] === NULL ? '' : $this->t('@ms ms', ['@ms' => round(($run['finished'] - $run['started']) * 1000)]),
          $this->result($run),
          (string) $run['host'],
        ];
      }
    }
    return [
      '#type' => 'table',
      '#header' => [
        $this->t('Job'),
        $this->t('Started'),
        $this->t('Duration'),
        $this->t('Result'),
        $this->t('Server'),
      ],
      '#rows' => $rows,
      '#empty' => $this->t('No runs are recorded.'),
      // The records have no cache tag of their own.
      '#cache' => ['tags' => [Collector::TAG], 'max-age' => 60],
    ];
  }

  /**
   * The next release of FreeUnit.
   */
  public function release(): array {
    $build = $this->start('project');
    $data = $this->collector->get('project')['data'];
    if (!$data) {
      return $build;
    }
    $next = $data['next_release'];
    $checks = $next['candidate']['checks'] ?? [];
    $items = [
      $this->t('Released: @version', ['@version' => $data['latest_release']['tag'] ?? '?']),
      $this->t('Next: @version, due @date', ['@version' => $next['milestone'] ?? '?', '@date' => $next['due'] ?? '?']),
      $this->t('Done: @closed of @all', [
        '@closed' => (int) ($next['closed_items'] ?? 0),
        '@all' => (int) ($next['closed_items'] ?? 0) + (int) ($next['open_items'] ?? 0),
      ]),
    ];
    if ($checks) {
      $items[] = $this->t('Checks of the candidate: @passed passed, @failed failed, @pending pending', [
        '@passed' => (int) ($checks['passed'] ?? 0),
        '@failed' => (int) ($checks['failed'] ?? 0),
        '@pending' => (int) ($checks['pending'] ?? 0),
      ]);
    }
    $build['release'] = ['#theme' => 'item_list', '#items' => $items];
    $url = $next['candidate']['url'] ?? '';
    if (str_starts_with($url, 'https://github.com/')) {
      $build['link'] = [
        '#type' => 'link',
        '#title' => $this->t('The candidate on GitHub'),
        '#url' => Url::fromUri($url),
      ];
    }
    return $build;
  }

  /**
   * The open work as a city: a street per milestone, a house per item.
   *
   * It is a list of links. The style sheet turns the links into houses, and the
   * script adds the finished houses and the lights.
   */
  public function city(): array {
    $build = $this->start('project');
    $data = $this->collector->get('project')['data'];
    if (!$data) {
      return $build;
    }
    $next = $data['next_release'];
    $streets = [];
    foreach ($data['milestones'] ?? [] as $milestone) {
      $title = (string) ($milestone['title'] ?? '?');
      $houses = [];
      foreach ($milestone['open'] ?? [] as $item) {
        $url = (string) ($item['url'] ?? '');
        if (!str_starts_with($url, 'https://github.com/')) {
          continue;
        }
        [$class, $state] = match (TRUE) {
          ($item['type'] ?? '') !== 'pull' => ['plot', $this->t('issue')],
          !empty($item['draft']) => ['draft', $this->t('draft')],
          default => ['ready', $this->t('in review')],
        };
        $name = $this->t('#@number, @state: @title', [
          '@number' => $item['number'] ?? '?',
          '@state' => $state,
          '@title' => $item['title'] ?? '',
        ]);
        $houses[] = [
          '#type' => 'link',
          '#title' => $name,
          '#url' => Url::fromUri($url),
          '#attributes' => ['title' => $name],
          '#wrapper_attributes' => ['class' => ['freeunit-house', "freeunit-house--$class"]],
        ];
      }
      // Only the next release has a count of the finished items.
      $done = $title === ($next['milestone'] ?? NULL) ? (int) ($next['closed_items'] ?? 0) : 0;
      if (!$houses && !$done) {
        continue;
      }
      $streets[] = [
        '#theme' => 'item_list',
        '#title' => $done
          ? $this->t('@milestone: @open open, @done done', [
            '@milestone' => $title,
            '@open' => count($houses),
            '@done' => $done,
          ])
          : $this->t('@milestone: @open open', ['@milestone' => $title, '@open' => count($houses)]),
        '#items' => $houses,
        '#attributes' => ['class' => ['freeunit-street'], 'data-done' => $done],
      ];
    }
    $build['city'] = [
      '#type' => 'container',
      '#attributes' => ['class' => ['freeunit-city']],
      '#attached' => ['library' => ['freeunit/city']],
      'streets' => $streets,
      'legend' => [
        '#type' => 'html_tag',
        '#tag' => 'p',
        '#value' => $this->t('Dashed: draft. Red: in review. Green: issue. Blue: done.'),
      ],
    ];
    return $build;
  }

  /**
   * Starts a panel with the age of its data and the last error.
   */
  protected function start(string $name): array {
    $record = $this->collector->get($name);
    $build = ['#cache' => ['tags' => [Collector::TAG]]];
    if ($record['error']) {
      $build['error'] = [
        '#theme' => 'status_messages',
        '#message_list' => ['warning' => [$record['error']]],
        '#status_headings' => ['warning' => $this->t('Warning message')],
      ];
    }
    $build['time'] = [
      '#type' => 'html_tag',
      '#tag' => 'p',
      '#value' => $record['time']
        ? $this->t('As of @time', ['@time' => $this->dates->format($record['time'], 'short')])
        : $this->t('No data yet. See the README of the module.'),
    ];
    return $build;
  }

  /**
   * Names the result of a run.
   */
  protected function result(array $run): TranslatableMarkup {
    return match (TRUE) {
      $run['finished'] !== NULL && $run['code'] === 0 => $this->t('done'),
      $run['finished'] !== NULL => $this->t('failed (@code)', ['@code' => $run['code'] ?? '?']),
      $run['started'] + $run['timeout'] < $this->time->getCurrentTime() => $this->t('killed'),
      default => $this->t('running'),
    };
  }

}
