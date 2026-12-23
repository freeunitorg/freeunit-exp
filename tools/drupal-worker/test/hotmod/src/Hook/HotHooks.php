<?php
namespace Drupal\hotmod\Hook;
use Drupal\Core\Hook\Attribute\Hook;
class HotHooks {
  #[Hook('hotmod_info')]
  public function info(): array { return ['H1']; }
  #[Hook('theme')]
  public function theme(): array { return ['hotmod_page' => ['variables' => ['m' => '']]]; }
}
