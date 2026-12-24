<?php

declare(strict_types=1);

namespace Drupal\freeunit\Plugin\Block;

use Drupal\Core\Block\Attribute\Block;
use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * Shows the open work as a city.
 */
#[Block(
  id: 'freeunit_city',
  admin_label: new TranslatableMarkup('FreeUnit city'),
  category: new TranslatableMarkup('FreeUnit'),
)]
class CityBlock extends PanelBlockBase {

  /**
   * {@inheritdoc}
   */
  public function build(): array {
    return $this->panels->city();
  }

}
