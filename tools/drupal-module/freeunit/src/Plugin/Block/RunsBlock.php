<?php

declare(strict_types=1);

namespace Drupal\freeunit\Plugin\Block;

use Drupal\Core\Block\Attribute\Block;
use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * Shows the last scheduled runs.
 */
#[Block(
  id: 'freeunit_runs',
  admin_label: new TranslatableMarkup('Scheduled runs'),
  category: new TranslatableMarkup('FreeUnit'),
)]
class RunsBlock extends PanelBlockBase {

  /**
   * {@inheritdoc}
   */
  public function build(): array {
    return $this->panels->runs();
  }

}
