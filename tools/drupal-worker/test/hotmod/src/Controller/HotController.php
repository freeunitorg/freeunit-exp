<?php
namespace Drupal\hotmod\Controller;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;
class HotController {
  const C = 'C1';
  public function page(Request $r, string $rmark): Response {
    $b = ['#theme' => 'hotmod_page', '#m' => implode(' ', [
      self::C, $rmark, implode(',', \Drupal::moduleHandler()->invokeAll('hotmod_info')),
      \Drupal::getContainer()->getParameter('hotmod.mark'),
      'X=' . \Drupal\Core\Site\Settings::get('hotmod', '-'),
      'G=' . \Drupal::config('system.site')->get('slogan'),
      'TR=' . \Drupal::translation()->translate('hot string', [], ['langcode' => 'es']),
      'I=' . \Drupal::service('extension.list.module')->getExtensionInfo('hotmod')['description'],
      $r->query->has('late') ? \Drupal\hotmod\Fresh\Late::V : '',
    ])];
    return new Response(trim((string) \Drupal::service('renderer')->renderInIsolation($b)) . "\n", 200, ['Content-Type' => 'text/plain']);
  }
}
