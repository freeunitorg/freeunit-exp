<?php

/**
 * Content for tests/run.sh: some of every entity type an upgrade has to keep.
 */

use Drupal\comment\Entity\Comment;
use Drupal\menu_link_content\Entity\MenuLinkContent;
use Drupal\node\Entity\Node;
use Drupal\taxonomy\Entity\Term;
use Drupal\user\Entity\User;

$user = User::create(['name' => 'editor', 'mail' => 'editor@example.invalid', 'status' => 1]);
$user->addRole('content_editor');
$user->save();

$tags = [];
foreach (['river', 'stone', 'lamp'] as $name) {
  $tags[] = $term = Term::create(['vid' => 'tags', 'name' => $name]);
  $term->save();
}

$dir = 'public://pics';
\Drupal::service('file_system')->prepareDirectory($dir, 3);

for ($i = 1; $i <= 9; $i++) {
  $image = imagecreatetruecolor(600, 400);
  imagefill($image, 0, 0, imagecolorallocate($image, 20 * $i, 90, 150));
  ob_start();
  imagepng($image);
  $file = \Drupal::service('file.repository')->writeData(ob_get_clean(), "$dir/p$i.png");

  $node = Node::create([
    'type' => 'article',
    'title' => "Article $i",
    'uid' => $user->id(),
    'created' => 1700000000 + $i * 86400,
    'body' => [
      'value' => "<h2>Part $i</h2><p>Text with <strong>strong</strong> and <a href=\"/node/1\">a link</a>.</p><ul><li>One</li><li>Two</li></ul>",
      'summary' => "Summary $i",
      'format' => 'full_html',
    ],
    'field_tags' => [$tags[$i % 3]->id()],
    'field_image' => ['target_id' => $file->id(), 'alt' => "Picture $i"],
    'path' => ['alias' => "/articles/$i"],
  ]);
  $node->save();
  // A second revision.
  $node->setNewRevision();
  $node->save();

  if ($i % 3 === 0) {
    Comment::create([
      'entity_type' => 'node',
      'entity_id' => $node->id(),
      'field_name' => 'comment',
      'comment_type' => 'comment',
      'subject' => "Reply $i",
      'uid' => $user->id(),
      'status' => 1,
      'comment_body' => ['value' => "A reply to article $i.", 'format' => 'basic_html'],
    ])->save();
  }
}

Node::create([
  'type' => 'page',
  'title' => 'About',
  'uid' => 1,
  'body' => ['value' => '<p>About this site.</p>', 'format' => 'basic_html'],
  'path' => ['alias' => '/about'],
])->save();
MenuLinkContent::create(['title' => 'About', 'link' => ['uri' => 'internal:/about'], 'menu_name' => 'main'])->save();

// CKEditor 4 is not in Drupal 10, so let the upgrade convert one editor.
\Drupal::service('module_installer')->install(['ckeditor']);
$storage = \Drupal::entityTypeManager()->getStorage('editor');
$storage->load('full_html')->delete();
$storage->create(['format' => 'full_html', 'editor' => 'ckeditor', 'image_upload' => ['status' => FALSE]])->save();
