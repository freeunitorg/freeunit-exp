<?php

declare(strict_types=1);

namespace Drupal\freeunit\Hook;

use Drupal\Component\Datetime\TimeInterface;
use Drupal\Core\Extension\Requirement\RequirementSeverity;
use Drupal\Core\Hook\Attribute\Hook;
use Drupal\Core\Site\Settings;
use Drupal\Core\StringTranslation\StringTranslationTrait;
use Drupal\freeunit\Collector;

/**
 * Hooks of the module.
 */
class FreeunitHooks {

  use StringTranslationTrait;

  /**
   * The age of the numbers, in seconds, from which on they are called old.
   */
  protected const int OLD = 900;

  public function __construct(
    protected Collector $collector,
    protected TimeInterface $time,
  ) {}

  /**
   * Implements hook_runtime_requirements().
   */
  #[Hook('runtime_requirements')]
  public function runtimeRequirements(): array {
    $record = $this->collector->get('status');
    $full = [];
    foreach ($record['data']['applications'] ?? [] as $name => $app) {
      if (($app['processes']['running'] ?? 0) > 0 && ($app['processes']['idle'] ?? 0) === 0) {
        $full[] = $name;
      }
    }
    $project = $this->collector->get('project');
    $has_status = (bool) Settings::get('freeunit_status');
    [$severity, $value] = match (TRUE) {
      !$has_status && !Settings::get('freeunit_project') => [RequirementSeverity::Info, $this->t('No source is set')],
      $has_status && $record['error'] !== NULL => [RequirementSeverity::Warning, $record['error']],
      $has_status && $record['time'] === NULL => [RequirementSeverity::Warning, $this->t('Nothing has been collected')],
      $has_status && $this->time->getCurrentTime() - $record['time'] > self::OLD => [
        RequirementSeverity::Warning,
        $this->t('The numbers are old. Does "dr freeunit:collect" run regularly?'),
      ],
      $has_status && $full !== [] => [
        RequirementSeverity::Warning,
        $this->t('No idle process at the last look: @names', ['@names' => implode(', ', $full)]),
      ],
      $project['error'] !== NULL => [RequirementSeverity::Warning, $project['error']],
      Settings::get('freeunit_project') && $project['data'] === NULL => [
        RequirementSeverity::Warning,
        $this->t('Nothing has been collected'),
      ],
      (strtotime($project['data']['stale_after'] ?? '') ?: PHP_INT_MAX) < $this->time->getCurrentTime() => [
        RequirementSeverity::Warning,
        $this->t('The state of the FreeUnit project is old.'),
      ],
      default => [RequirementSeverity::OK, $this->t('Working')],
    };
    return [
      'freeunit' => [
        'title' => $this->t('FreeUnit'),
        'value' => $value,
        'severity' => $severity,
      ],
    ];
  }

}
