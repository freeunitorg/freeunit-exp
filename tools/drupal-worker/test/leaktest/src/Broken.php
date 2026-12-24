<?php
namespace Drupal\leaktest;
/** Its constructor throws an \Error when ?broken=1. */
class Broken {
  public function __construct($x) {
    if (\Drupal::request()->query->get('broken')) { throw new \TypeError('broken constructor'); }
  }
}
