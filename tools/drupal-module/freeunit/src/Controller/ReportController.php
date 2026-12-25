<?php

declare(strict_types=1);

namespace Drupal\freeunit\Controller;

use Drupal\Core\Controller\ControllerBase;
use Drupal\freeunit\Panels;

/**
 * The page with all panels.
 */
class ReportController extends ControllerBase {

  public function __construct(protected Panels $panels) {}

  /**
   * Builds the page.
   */
  public function page(): array {
    $build = [];
    $panels = [
      'server' => [$this->t('Server'), $this->panels->server()],
      'runs' => [$this->t('Scheduled runs'), $this->panels->runs(20)],
      'release' => [$this->t('FreeUnit release'), $this->panels->release()],
      'city' => [$this->t('FreeUnit city'), $this->panels->city()],
    ];
    foreach ($panels as $name => [$title, $panel]) {
      $build[$name] = [
        '#type' => 'details',
        '#open' => TRUE,
        '#title' => $title,
        'panel' => $panel,
      ];
    }
    return $build;
  }

}
