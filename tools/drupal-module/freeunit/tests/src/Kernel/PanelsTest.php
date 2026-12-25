<?php

declare(strict_types=1);

namespace Drupal\Tests\freeunit\Kernel;

use Drupal\Core\Extension\Requirement\RequirementSeverity;
use Drupal\Core\Session\AnonymousUserSession;
use Drupal\freeunit\Address;
use Drupal\freeunit\Collector;
use Drupal\freeunit\Hook\FreeunitHooks;
use Drupal\freeunit\Panels;
use Drupal\freeunit\StatusReader;
use Drupal\KernelTests\KernelTestBase;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\Group;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;

/**
 * Tests the collector and the panels with files as sources.
 */
#[Group('freeunit')]
#[RunTestsInSeparateProcesses]
class PanelsTest extends KernelTestBase {

  /**
   * {@inheritdoc}
   */
  protected static $modules = ['system', 'user', 'block', 'freeunit'];

  /**
   * {@inheritdoc}
   */
  protected function setUp(): void {
    parent::setUp();
    $this->installConfig(['system']);
  }

  /**
   * Writes a status file and sets it as the source.
   */
  protected function writeStatus(int $idle, int $total = 1234): string {
    $file = $this->siteDirectory . '/status.json';
    file_put_contents($file, json_encode([
      'connections' => ['accepted' => 7, 'active' => 1, 'idle' => 2, 'closed' => 4],
      'requests' => ['total' => $total],
      'applications' => [
        '<b>site</b>' => [
          'processes' => ['running' => 3, 'starting' => 0, 'idle' => $idle],
          'requests' => ['active' => 1],
        ],
      ],
    ]));
    $this->setSetting('freeunit_status', $file);
    return $file;
  }

  /**
   * Renders a panel to text.
   */
  protected function text(array $build): string {
    $this->render($build);
    return $this->getTextContent();
  }

  /**
   * Tests the server panel, a failed fetch and the status report.
   */
  public function testServer(): void {
    $collector = $this->container->get(Collector::class);
    $panels = $this->container->get(Panels::class);
    $severity = fn () => $this->container->get(FreeunitHooks::class)->runtimeRequirements()['freeunit']['severity'];

    $this->assertStringContainsString('No data yet', $this->text($panels->server()));

    $file = $this->writeStatus(2);
    $this->assertSame(['status' => NULL], $collector->collect());
    $text = $this->text($panels->server());
    $this->assertStringContainsString('1234', $text);
    $this->assertStringContainsString('&lt;b&gt;site&lt;/b&gt;', $text, 'The name is shown as text, not as markup.');
    $this->assertSame(RequirementSeverity::OK, $severity());

    $this->writeStatus(0);
    $collector->collect();
    $this->assertSame(RequirementSeverity::Warning, $severity());

    // An old file is called old, even if it was read just now.
    $this->writeStatus(2);
    touch($file, time() - 3600);
    $collector->collect();
    $this->assertSame(RequirementSeverity::Warning, $severity());

    // A failed fetch keeps the last numbers and says what failed.
    file_put_contents($file, 'broken');
    $this->assertNotNull($collector->collect()['status']);
    $text = $this->text($panels->server());
    $this->assertStringContainsString('1234', $text);
    $this->assertStringContainsString('not the status of FreeUnit', $text);
    $this->assertSame(RequirementSeverity::Warning, $severity());
  }

  /**
   * Tests the results of the scheduled runs.
   */
  public function testRuns(): void {
    $run = [
      'id' => 'a',
      'host' => 'one',
      'started' => time() - 100,
      'timeout' => 10,
      'finished' => NULL,
      'code' => NULL,
    ];
    $this->container->get('keyvalue')->get('freeunit_jobs.runs')->setMultiple([
      'cron' => [
        ['started' => time() - 1] + $run,
        ['finished' => $run['started'] + 0.023, 'code' => 0] + $run,
        ['finished' => $run['started'] + 1, 'code' => 3] + $run,
        $run,
      ],
    ]);
    $text = $this->text($this->container->get(Panels::class)->runs());
    foreach (['running', 'done', '23 ms', 'failed (3)', 'killed'] as $word) {
      $this->assertStringContainsString($word, $text);
    }
  }

  /**
   * Tests the release panel and the city.
   */
  public function testRelease(): void {
    $file = $this->siteDirectory . '/state.json';
    file_put_contents($file, json_encode([
      'version' => 1,
      'generated_at' => '2026-12-24T02:45:25Z',
      'latest_release' => ['tag' => '1.37.3'],
      'next_release' => [
        'milestone' => '1.37.4',
        'due' => '2026-12-31',
        'open_items' => 19,
        'closed_items' => 68,
        'candidate' => ['url' => 'javascript:alert(1)', 'checks' => ['passed' => 78, 'failed' => 0, 'pending' => 0]],
      ],
      'milestones' => [
        [
          'title' => '1.37.4',
          'open' => [
            [
              'number' => 7,
              'type' => 'pull',
              'title' => '<i>Fix</i>',
              'draft' => TRUE,
              'url' => 'https://github.com/freeunitorg/freeunit/pull/7',
            ],
            ['number' => 8, 'type' => 'pull', 'title' => 'Bad', 'draft' => FALSE, 'url' => 'javascript:alert(2)'],
          ],
        ],
        ['title' => '1.38.1', 'open' => []],
      ],
    ]));
    $this->setSetting('freeunit_project', $file);
    $this->assertSame(['project' => NULL], $this->container->get(Collector::class)->collect());
    $text = $this->text($this->container->get(Panels::class)->release());
    $this->assertStringContainsString('Done: 68 of 87', $text);
    $this->assertStringContainsString('78 passed', $text);
    $this->assertStringNotContainsString('javascript', $this->getRawContent());

    $text = $this->text($this->container->get(Panels::class)->city());
    $this->assertStringContainsString('1.37.4: 1 open, 68 done', $text);
    $this->assertStringContainsString('#7, draft: &lt;i&gt;Fix&lt;/i&gt;', $text);
    $this->assertStringNotContainsString('1.38.1', $text, 'An empty street is left out.');
    $this->assertStringNotContainsString('javascript:', $this->getRawContent());
  }

  /**
   * Tests that the blocks can be created and ask for the permission.
   */
  public function testBlocks(): void {
    $manager = $this->container->get('plugin.manager.block');
    foreach (['freeunit_server', 'freeunit_runs', 'freeunit_release', 'freeunit_city'] as $id) {
      $block = $manager->createInstance($id);
      $this->assertNotEmpty($block->build());
      $this->assertFalse($block->access(new AnonymousUserSession()));
    }
  }

  /**
   * Tests that the city shows what changed between two collections.
   */
  public function testCityChanges(): void {
    $file = $this->siteDirectory . '/state.json';
    $this->setSetting('freeunit_project', $file);
    $write = function (string $time, int $closed, bool $draft, int $pending, int $failed) use ($file): string {
      file_put_contents($file, json_encode([
        'version' => 1,
        'generated_at' => date('c', strtotime($time)),
        'stale_after' => date('c', strtotime("$time +3 hours")),
        'next_release' => [
          'milestone' => '1.37.4',
          'closed_items' => $closed,
          'candidate' => ['number' => 7, 'checks' => ['pending' => $pending, 'failed' => $failed]],
        ],
        'milestones' => [
          [
            'title' => '1.37.4',
            'open' => [
              ['number' => 7, 'type' => 'pull', 'draft' => $draft, 'url' => 'https://github.com/a/b/pull/7'],
              ['number' => 8, 'type' => 'pull', 'draft' => TRUE, 'url' => 'https://github.com/a/b/pull/8'],
            ],
          ],
        ],
      ]));
      $this->container->get(Collector::class)->collect();
      $build = $this->container->get(Panels::class)->city();
      return $this->text($build);
    };

    $text = $write('-2 hours', 5, TRUE, 0, 0);
    $this->assertStringContainsString('#7, draft:', $text, 'The first look knows no news.');
    $this->assertStringNotContainsString('Fireworks:', $text);

    $text = $write('-1 hour', 7, FALSE, 3, 1);
    $this->assertStringContainsString('#7, in review, new or changed, checks are running, checks failed:', $text);
    $this->assertStringContainsString('#8, draft:', $text);
    $this->assertStringContainsString('2 items were finished', $text);

    // News stay for a day, however often the data is collected.
    $text = $write('-30 minutes', 7, FALSE, 0, 0);
    $this->assertStringContainsString('#7, in review, new or changed:', $text);
    $this->assertStringContainsString('2 items were finished', $text);
    $text = $write('+2 days', 7, FALSE, 0, 0);
    $this->assertStringNotContainsString('Fireworks:', $text);
  }

  /**
   * Tests that a title leads to a quarter, a type and tags.
   */
  #[DataProvider('providerAddress')]
  public function testAddress(string $title, string $quarter, string $kind, array $tags): void {
    $address = Address::of($title);
    $this->assertSame([$quarter, $kind, $tags], [$address->quarter, $address->kind, $address->tags]);
  }

  /**
   * Titles of pull requests and issues of FreeUnit.
   */
  public static function providerAddress(): array {
    return [
      ['fix(router): keep the idle timer right', 'core', 'fix', ['router']],
      ['feat(h2): progress timer', 'http', 'feature', ['h2']],
      ['feat(docker): add a dev kit image', 'build', 'feature', ['docker']],
      ['router, h1proto, conf: queue retraction', 'core', 'unknown', ['router', 'http', 'conf']],
      ['access log: write REDACTED', 'core', 'unknown', ['access log']],
      ['Main, Tests: follow-up', 'core', 'unknown', ['main']],
      ['Node.js: aligned more calls', 'languages', 'unknown', ['node']],
      ['test(python): check the body', 'tests', 'tests', ['python']],
      ['docs(acme): use the lego 5 commands', 'docs', 'docs', ['acme']],
      ['build(deps): Bump something', 'build', 'build', ['build', 'deps']],
      ['Fix control socket defects', 'other', 'fix', []],
      ['Keep a stored configuration: a note', 'other', 'unknown', []],
      ['1.38: decisions', 'other', 'unknown', []],
      ['', 'other', 'unknown', []],
    ];
  }

  /**
   * Tests that the legend counts the houses it can light.
   */
  public function testLegend(): void {
    $file = $this->siteDirectory . '/state.json';
    $this->setSetting('freeunit_project', $file);
    $item = static fn (int $number, string $title, bool $draft): array => [
      'number' => $number,
      'type' => 'pull',
      'title' => $title,
      'draft' => $draft,
      'url' => "https://github.com/a/b/pull/$number",
    ];
    file_put_contents($file, json_encode([
      'version' => 1,
      'next_release' => [],
      'milestones' => [
        ['title' => '1', 'open' => [$item(1, 'fix(tls): a', TRUE), $item(2, 'tls: b', FALSE)]],
        ['title' => '2', 'open' => [$item(3, 'fix(php): c', TRUE)]],
      ],
    ]));
    $this->container->get(Collector::class)->collect();
    $build = $this->container->get(Panels::class)->city();
    $text = $this->text($build);
    $lines = [
      'Building site: draft: 2',
      'House: in review: 1',
      'Garden: issue: 0',
      'Fix: 2',
      'tls: 2',
      'TLS: 2',
      'Languages: 1',
    ];
    foreach ($lines as $line) {
      $this->assertStringContainsString($line, $text);
    }
    $this->assertStringNotContainsString('php: 1', $text, 'A tag of one house is left out.');
    $this->assertCount(2, $this->cssSelect('.freeunit-quarter--tls li[data-marks~=tag-tls]'));
  }

  /**
   * Tests the status report of a site with only the project as a source.
   */
  public function testProjectRequirement(): void {
    $requirement = fn (): array => $this->container->get(FreeunitHooks::class)->runtimeRequirements()['freeunit'];
    $this->assertSame(RequirementSeverity::Info, $requirement()['severity']);

    $file = $this->siteDirectory . '/state.json';
    $this->setSetting('freeunit_project', $file);
    $this->assertStringContainsString('Nothing has been collected', (string) $requirement()['value']);
    $collect = function (string $stale) use ($file): void {
      file_put_contents($file, json_encode([
        'version' => 1,
        'stale_after' => date('c', strtotime($stale)),
        'next_release' => [],
      ]));
      $this->container->get(Collector::class)->collect();
    };
    $collect('+1 hour');
    $this->assertSame(RequirementSeverity::OK, $requirement()['severity']);
    $collect('-1 hour');
    $this->assertSame(RequirementSeverity::Warning, $requirement()['severity']);
    $this->assertStringContainsString('is old', (string) $requirement()['value']);
    unlink($file);
    $this->container->get(Collector::class)->collect();
    $this->assertStringContainsString('not the project state', (string) $requirement()['value']);
  }

  /**
   * Tests the requests per minute.
   */
  public function testRate(): void {
    $collector = $this->container->get(Collector::class);
    $now = time();
    $collect = function (int $total, int $age) use ($collector, $now): ?float {
      $file = $this->writeStatus(1, $total);
      touch($file, $now - $age);
      $collector->collect();
      return $collector->get('status')['rate'];
    };
    $this->assertNull($collect(100, 180));
    $this->assertSame(60.0, $collect(160, 120));
    $this->assertSame(60.0, $collect(160, 120), 'The same file keeps the rate.');
    $this->assertNull($collect(5, 60), 'The server was restarted.');
  }

  /**
   * Tests the socket reader against a small server.
   */
  #[DataProvider('providerSocket')]
  public function testSocket(int $config, int $size, string $expected): void {
    $socket = sys_get_temp_dir() . '/freeunit-' . getmypid() . '.sock';
    $server = stream_socket_server("unix://$socket");
    $child = pcntl_fork();
    if ($child === 0) {
      while ($client = @stream_socket_accept($server, 5)) {
        $request = fgets($client);
        while (trim((string) fgets($client)) !== '');
        $body = str_pad('{"applications": {}, "connections": {}}', $size);
        $code = str_contains($request, '/config') ? $config : 200;
        @fwrite($client, "HTTP/1.1 $code X\r\nConnection: close\r\nContent-Length: " . strlen($body) . "\r\n\r\n$body");
        fclose($client);
      }
      // Leave without the shutdown functions of the test.
      posix_kill(getmypid(), SIGKILL);
    }
    try {
      $result = 'read ' . count((new StatusReader())->read("unix:$socket")['data']);
    }
    catch (\RuntimeException $e) {
      $result = $e->getMessage();
    }
    finally {
      posix_kill($child, SIGKILL);
      pcntl_waitpid($child, $status);
      unlink($socket);
    }
    $this->assertStringContainsString($expected, $result);
  }

  /**
   * Data for testSocket().
   */
  public static function providerSocket(): array {
    return [
      'status socket' => [404, 0, 'read 2'],
      'control socket' => [200, 0, 'This is the control socket.'],
      'something else' => [500, 0, 'does not look like the status socket'],
      'too large' => [404, 5000000, 'too large'],
    ];
  }

}
