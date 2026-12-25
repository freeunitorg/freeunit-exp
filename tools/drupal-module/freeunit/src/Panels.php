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
      $items[] = $this->t('Checks of the candidate: @passed passed, @failed failed, @pending pending, @skipped skipped', [
        '@passed' => (int) ($checks['passed'] ?? 0),
        '@failed' => (int) ($checks['failed'] ?? 0),
        '@pending' => (int) ($checks['pending'] ?? 0),
        '@skipped' => (int) ($checks['skipped'] ?? 0),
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
   * It is a list of links with classes. The style sheet and the script draw the
   * houses and move them. Every movement but the decoration stands for a fact
   * that is in the text as well.
   */
  public function city(): array {
    $build = $this->start('project');
    $record = $this->collector->get('project');
    if (!$record['data']) {
      return $build;
    }
    $next = $record['data']['next_release'];
    $day = $this->time->getCurrentTime() - 86400;
    $streets = [];
    $counts = [];
    $open = 0;
    foreach ($record['data']['milestones'] ?? [] as $milestone) {
      $title = (string) ($milestone['title'] ?? '?');
      $quarters = array_fill_keys(Address::quarters(), []);
      foreach ($milestone['open'] ?? [] as $item) {
        $since = $record['items'][$item['number'] ?? 0]['since'] ?? 0;
        $checks = ($item['number'] ?? NULL) === ($next['candidate']['number'] ?? 0) ? $next['candidate']['checks'] ?? [] : [];
        $address = Address::of((string) ($item['title'] ?? ''));
        if ($house = $this->house($item, $address, $since > $day, $checks)) {
          $quarters[$address->quarter][] = $house;
          foreach (explode(' ', $house['#wrapper_attributes']['data-marks']) as $mark) {
            $counts[$mark] = ($counts[$mark] ?? 0) + 1;
          }
        }
      }
      $quarters = array_filter($quarters);
      $houses = array_sum(array_map(count(...), $quarters));
      $open += $houses;
      // Only the next release has a count of the finished items.
      $is_next = $title === ($next['milestone'] ?? NULL);
      $done = $is_next ? (int) ($next['closed_items'] ?? 0) : 0;
      if (!$houses && !$done) {
        continue;
      }
      $street = [
        '#type' => 'container',
        '#attributes' => ['class' => ['freeunit-street'], 'data-name' => $title],
        'name' => [
          '#type' => 'html_tag',
          '#tag' => 'h3',
          '#value' => $done
            ? $this->t('@milestone: @open open, @done done', [
              '@milestone' => $title,
              '@open' => $houses,
              '@done' => $done,
            ])
            : $this->t('@milestone: @open open', ['@milestone' => $title, '@open' => $houses]),
        ],
      ];
      foreach ($quarters as $name => $items) {
        $street[$name] = $this->quarter($name, $this->quarterName($name), $items);
      }
      if ($done) {
        $street['done'] = $this->quarter('done', $this->t('Done'), [], $done);
      }
      $streets[] = $street;
    }

    $fresh = array_sum(array_column(
      array_filter($record['done'], static fn (array $done): bool => $done['time'] > $day),
      'count',
    ));
    $rate = $this->collector->get('status')['rate'];
    $news = [];
    if ($fresh) {
      $news[] = $this->formatPlural($fresh, 'Fireworks: 1 item was finished in the last day.', 'Fireworks: @count items were finished in the last day.');
    }
    if ($rate !== NULL) {
      $news[] = $this->t('Traffic: @rate requests per minute to this server.', ['@rate' => round($rate, 1)]);
    }
    $build['city'] = [
      '#type' => 'container',
      '#attributes' => [
        'class' => ['freeunit-city'],
        'data-finished' => $fresh,
        'data-rate' => round($rate ?? 0, 1),
      ],
      '#attached' => ['library' => ['freeunit/city']],
      'legend' => $this->legend($counts, $open),
      'streets' => $streets,
      'news' => ['#theme' => 'item_list', '#items' => $news, '#access' => $news !== []],
    ];
    return $build;
  }

  /**
   * One quarter of a street.
   */
  protected function quarter(string $name, TranslatableMarkup $title, array $houses, int $done = 0): array {
    return [
      '#type' => 'container',
      '#attributes' => [
        'class' => ['freeunit-quarter', "freeunit-quarter--$name"],
        'data-quarter' => $name,
        'data-name' => $title,
        'data-done' => $done,
      ],
      'name' => [
        '#type' => 'html_tag',
        '#tag' => 'h4',
        '#value' => $this->t('@quarter: @count', ['@quarter' => $title, '@count' => $done ?: count($houses)]),
      ],
      'houses' => ['#theme' => 'item_list', '#items' => $houses, '#access' => $houses !== []],
    ];
  }

  /**
   * Names a quarter for people.
   */
  protected function quarterName(string $name): TranslatableMarkup {
    return match ($name) {
      'core' => $this->t('Router and core'),
      'http' => $this->t('HTTP'),
      'tls' => $this->t('TLS'),
      'languages' => $this->t('Languages'),
      'tests' => $this->t('Tests'),
      'docs' => $this->t('Documentation'),
      'build' => $this->t('Build and release'),
      default => $this->t('Other'),
    };
  }

  /**
   * Explains the marks of the houses and counts them.
   *
   * The script turns each line with a mark into a filter.
   */
  protected function legend(array $counts, int $open): array {
    $groups = [
      'state' => [$this->t('State'), [
        'state-draft' => $this->t('Building site: draft'),
        'state-ready' => $this->t('House: in review'),
        'state-plot' => $this->t('Garden: issue'),
        'is-new' => $this->t('String of lights: new or changed in the last day'),
        'is-busy' => $this->t('Smoke: checks are running'),
        'is-broken' => $this->t('Red flag: checks failed'),
      ]],
      'kind' => [$this->t('Type'), [
        'kind-fix' => $this->t('Fix'),
        'kind-feature' => $this->t('New feature'),
        'kind-cleanup' => $this->t('Cleanup'),
        'kind-tests' => $this->t('Tests'),
        'kind-docs' => $this->t('Documentation'),
        'kind-build' => $this->t('Build and release'),
        'kind-unknown' => $this->t('Not named in the title'),
      ]],
    ];
    // A tag with one house is no group.
    $tags = array_filter($counts, static fn (int $count, string $mark): bool => $count > 1 && str_starts_with($mark, 'tag-'), ARRAY_FILTER_USE_BOTH);
    arsort($tags);
    foreach (array_keys($tags) as $mark) {
      $tags[$mark] = substr(strtr($mark, '_', ' '), 4);
    }
    $groups['tag'] = [$this->t('Tag'), $tags];

    $build = [
      '#type' => 'container',
      '#attributes' => ['class' => ['freeunit-legend'], 'data-open' => $open],
    ];
    foreach ($groups as $group => [$title, $marks]) {
      $items = [];
      foreach ($marks as $mark => $name) {
        $items[] = [
          '#markup' => $this->t('@name: @count', ['@name' => $name, '@count' => $counts[$mark] ?? 0]),
          '#wrapper_attributes' => [
            'data-mark' => $mark,
            'data-name' => $name,
            'data-count' => $counts[$mark] ?? 0,
          ],
        ];
      }
      $build[$group] = [
        '#theme' => 'item_list',
        '#title' => $title,
        '#items' => $items,
        '#access' => $items !== [],
      ];
    }
    return $build;
  }

  /**
   * One house of the city, or an empty array if the item has no good address.
   */
  protected function house(array $item, Address $address, bool $new, array $checks): array {
    $url = (string) ($item['url'] ?? '');
    if (!str_starts_with($url, 'https://github.com/')) {
      return [];
    }
    [$class, $state] = match (TRUE) {
      ($item['type'] ?? '') !== 'pull' => ['plot', $this->t('issue')],
      !empty($item['draft']) => ['draft', $this->t('draft')],
      default => ['ready', $this->t('in review')],
    };
    $classes = ['freeunit-house', "freeunit-house--$class"];
    $marks = ["state-$class", "kind-$address->kind"];
    foreach ($address->tags as $tag) {
      $marks[] = 'tag-' . strtr($tag, ' ', '_');
    }
    $states = [$state];
    if ($new) {
      $classes[] = 'is-new';
      $states[] = $this->t('new or changed');
    }
    if (!empty($checks['pending'])) {
      $classes[] = 'is-busy';
      $states[] = $this->t('checks are running');
    }
    if (!empty($checks['failed'])) {
      $classes[] = 'is-broken';
      $states[] = $this->t('checks failed');
    }
    $name = $this->t('#@number, @states: @title', [
      '@number' => $item['number'] ?? '?',
      '@states' => implode(', ', $states),
      '@title' => $item['title'] ?? '',
    ]);
    return [
      '#type' => 'link',
      '#title' => $name,
      '#url' => Url::fromUri($url),
      '#attributes' => ['title' => $name],
      '#wrapper_attributes' => [
        'class' => $classes,
        'data-marks' => implode(' ', [...$marks, ...array_slice($classes, 2)]),
      ],
    ];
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
