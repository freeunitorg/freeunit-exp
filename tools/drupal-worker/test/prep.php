<?php
// CLI, cwd = web: enables the test module, roles, users with a password, adds a layout of extra state. Run as the site's user.
use Drupal\Core\DrupalKernel; use Symfony\Component\HttpFoundation\Request;
$loader = require 'autoload.php';
$r = Request::create('http://127.0.0.1/'); $k = DrupalKernel::createFromRequest($r, $loader, 'prod'); $k->boot(); $k->preHandle($r);
\Drupal::service('extension.list.module')->reset();
\Drupal::service('module_installer')->install(['leaktest']);
$ed = \Drupal\user\Entity\Role::load('editor') ?? \Drupal\user\Entity\Role::create(['id' => 'editor', 'label' => 'Editor']);
foreach (['access content','access content overview','administer nodes','edit any article content','create article content','access toolbar','view the administration theme','use text format basic_html','access administration pages'] as $p) { try { $ed->grantPermission($p)->save(); } catch (\Throwable $e) { $ed->revokePermission($p); } }
foreach (['alice' => ['editor'], 'bob' => []] as $n => $roles) { $u = \Drupal\user\Entity\User::create(['name' => $n, 'mail' => "$n@example.com", 'pass' => "$n-pass", 'status' => 1, 'timezone' => $n === 'bob' ? 'Asia/Tokyo' : 'Europe/Paris']); foreach ($roles as $x) $u->addRole($x); $u->save(); }

// Per-user theme settings: alice has her own colour and density.
\Drupal::configFactory()->getEditable('default_admin.settings')->set('show_user_theme_settings', TRUE)->save();
$ud = \Drupal::service('user.data'); $uid = user_load_by_name('alice')->id();
$ud->set('default_admin', $uid, 'enable_user_settings', TRUE); $ud->set('default_admin', $uid, 'settings', ['preset_accent_color' => 'red', 'layout_density' => 'small']);
// Views that use the "static" variables of the views module.
$field = fn($id, $o = []) => [$id => ['id' => $id, 'table' => 'node_field_data', 'field' => $id, 'entity_type' => 'node', 'entity_field' => $id, 'plugin_id' => 'field', 'label' => '', 'settings' => ['link_to_entity' => FALSE]] + $o];
$filter = fn($id, $value, $o = []) => [$id . ($o['operator'] ?? '') => ['id' => $id . ($o['operator'] ?? ''), 'table' => 'node_field_data', 'field' => $id, 'entity_type' => 'node', 'entity_field' => $id, 'value' => $value] + $o];
$base = ['access' => ['type' => 'none'], 'cache' => ['type' => 'tag'], 'pager' => ['type' => 'some', 'options' => ['items_per_page' => 5]], 'style' => ['type' => 'default'], 'row' => ['type' => 'fields'], 'fields' => $field('title') + $field('nid') + $field('created'), 'sorts' => ['nid' => ['id' => 'nid', 'table' => 'node_field_data', 'field' => 'nid', 'order' => 'ASC', 'plugin_id' => 'standard']], 'title' => 'leak'];
$long = $filter('title', ['value' => 3], ['operator' => 'longerthan', 'plugin_id' => 'string']) + $filter('langcode', ['en' => 'en'], ['plugin_id' => 'language', 'operator' => 'in']);
$long['titlelongerthan']['value'] = 3;
$mk = function ($id, $path, $opts, $display = 'page') use ($base) {
  \Drupal\views\Entity\View::create(['id' => $id, 'label' => $id, 'base_table' => 'node_field_data', 'base_field' => 'nid', 'display' => [
    'default' => ['id' => 'default', 'display_plugin' => 'default', 'display_title' => 'Master', 'position' => 0, 'display_options' => $opts + $base],
    'd1' => ['id' => 'd1', 'display_plugin' => $display, 'display_title' => 'd', 'position' => 1, 'display_options' => ['path' => $path] + ($display === 'feed' ? $opts : [])],
  ]])->save();
};
$mk('leak_long', 'leak-long', ['filters' => $long]);
$mk('leak_long2', 'leak-long2/%', ['filters' => $long, 'arguments' => ['nid' => ['id' => 'nid', 'table' => 'node_field_data', 'field' => 'nid', 'plugin_id' => 'numeric', 'not' => TRUE, 'default_action' => 'ignore']]]);
$mk('leak_feed', 'leak-feed.xml', ['cache' => ['type' => 'none'], 'filters' => $long, 'style' => ['type' => 'rss'], 'row' => ['type' => 'rss_fields', 'options' => ['title_field' => 'title', 'link_field' => 'nid', 'description_field' => 'title', 'creator_field' => 'title', 'date_field' => 'created', 'guid_field_options' => ['guid_field' => 'nid', 'guid_field_is_permalink' => FALSE]]]], 'feed');
$exp = ['title' => ['id' => 'title', 'table' => 'node_field_data', 'field' => 'title', 'plugin_id' => 'string', 'operator' => 'contains', 'value' => '', 'exposed' => TRUE, 'expose' => ['identifier' => 'kw', 'operator_id' => 'kw_op', 'label' => 'Q']]];
$mk('leak_req', 'leak-req', ['cache' => ['type' => 'none'], 'filters' => $exp, 'exposed_form' => ['type' => 'input_required', 'options' => ['text_input_required' => 'Type something', 'text_input_required_format' => 'plain_text']]]);
\Drupal::service('router.builder')->rebuild();
echo "prepared ", getcwd(), "\n";
