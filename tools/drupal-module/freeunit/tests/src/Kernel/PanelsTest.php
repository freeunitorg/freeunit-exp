<?php

declare(strict_types=1);

namespace Drupal\Tests\freeunit\Kernel;

use Drupal\Core\Extension\Requirement\RequirementSeverity;
use Drupal\Core\Session\AnonymousUserSession;
use Drupal\freeunit\Collector;
use Drupal\freeunit\Hook\FreeunitHooks;
use Drupal\freeunit\Panels;
use Drupal\KernelTests\KernelTestBase;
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
  protected function writeStatus(int $idle): string {
    $file = $this->siteDirectory . '/status.json';
    file_put_contents($file, json_encode([
      'connections' => ['accepted' => 7, 'active' => 1, 'idle' => 2, 'closed' => 4],
      'requests' => ['total' => 1234],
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

}
