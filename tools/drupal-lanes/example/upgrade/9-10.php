<?php

/**
 * Runs with Drupal 9 on the copy of the database that Drupal 10 will update:
 * CKEditor 4, the old themes and five modules are not in Drupal 10.
 */

use Drupal\editor\Entity\Editor;

$installer = \Drupal::service('module_installer');
$enabled = fn (array $m) => array_values(array_filter($m, [\Drupal::moduleHandler(), 'moduleExists']));

// Text editors: the settings that Drupal itself proposes for CKEditor 5.
$installer->install(['ckeditor5']);
foreach (Editor::loadMultiple() as $editor) {
  if ($editor->getEditor() === 'ckeditor') {
    [$new] = \Drupal::service('ckeditor5.smart_default_settings')
      ->computeSmartDefaultSettings($editor, $editor->getFilterFormat());
    $new->getFilterFormat()->save();
    $new->save();
  }
}

// Themes: Olivero instead of Bartik, Claro instead of Seven.
$themes = \Drupal::service('theme_installer');
$themes->install(['olivero', 'claro']);
\Drupal::configFactory()->getEditable('system.theme')
  ->set('default', 'olivero')->set('admin', 'claro')->save();
\Drupal::service('theme_handler')->reset();
$old = array_intersect(['bartik', 'seven', 'classy', 'stable'], array_keys(\Drupal::service('theme_handler')->listInfo()));
if ($old) {
  $themes->uninstall($old);
}

$installer->uninstall($enabled(['ckeditor', 'color', 'quickedit', 'rdf', 'hal', 'aggregator']));
