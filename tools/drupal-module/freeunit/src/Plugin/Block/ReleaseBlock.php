<?php

declare(strict_types=1);

namespace Drupal\freeunit\Plugin\Block;

use Drupal\Core\Block\Attribute\Block;
use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * Shows how far the next release is.
 */
#[Block(
  id: 'freeunit_release',
  admin_label: new TranslatableMarkup('FreeUnit release'),
  category: new TranslatableMarkup('FreeUnit'),
)]
class ReleaseBlock extends PanelBlockBase {

  /**
   * {@inheritdoc}
   */
  public function build(): array {
    return $this->panels->release();
  }

}
