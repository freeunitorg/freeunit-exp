<?php

declare(strict_types=1);

namespace Drupal\freeunit\Plugin\Block;

use Drupal\Core\Block\Attribute\Block;
use Drupal\Core\StringTranslation\TranslatableMarkup;

/**
 * Shows the load of the server.
 */
#[Block(
  id: 'freeunit_server',
  admin_label: new TranslatableMarkup('FreeUnit server'),
  category: new TranslatableMarkup('FreeUnit'),
)]
class ServerBlock extends PanelBlockBase {

  /**
   * {@inheritdoc}
   */
  public function build(): array {
    return $this->panels->server();
  }

}
