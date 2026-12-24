<?php

/**
 * @file
 * PHPUnit bootstrap for Drupal that turns install snapshots on.
 *
 * Usage: DRUPAL_TEST_SNAPSHOT=$(mktemp -d) phpunit -c core --bootstrap .../snapshot/bootstrap.php ...
 *
 * No file of core is changed: the class loader gets a copy of the trait
 * FunctionalTestSetupTrait in which one call is replaced. If core changes that
 * line, this file stops the run instead of doing nothing.
 */

declare(strict_types=1);

require_once getcwd() . (is_dir(getcwd() . '/core') ? '/core' : '') . '/tests/bootstrap.php';

if (getenv('DRUPAL_TEST_SNAPSHOT')) {
  (static function (string $dir): void {
    $name = 'Drupal\Core\Test\FunctionalTestSetupTrait';
    $root = dirname((new ReflectionFunction('drupal_phpunit_populate_class_loader'))->getFileName(), 3);
    $copy = "$dir/lib/Drupal/Core/Test/FunctionalTestSetupTrait.php";
    if (!is_file($copy)) {
      $source = "$root/core/lib/Drupal/Core/Test/FunctionalTestSetupTrait.php";
      $code = str_replace('    install_drupal($this->classLoader, $parameters);',
        '    \TestSnapshot\InstallSnapshot::install($this->classLoader, $parameters, $this->siteDirectory, $this->databasePrefix, $this->rootUser);',
        file_get_contents($source), $count);
      if ($count !== 1) {
        fwrite(STDERR, "snapshot: FunctionalTestSetupTrait::doInstall() has changed, cannot hook in\n");
        exit(2);
      }
      $code = str_replace('__DIR__', var_export(dirname($source), TRUE), $code);
      is_dir(dirname($copy)) || mkdir(dirname($copy), 0777, TRUE);
      file_put_contents("$copy." . getmypid(), $code);
      rename("$copy." . getmypid(), $copy);
    }
    (require "$root/autoload.php")->addClassMap([$name => $copy, 'TestSnapshot\InstallSnapshot' => __DIR__ . '/InstallSnapshot.php']);
  })(getenv('DRUPAL_TEST_SNAPSHOT'));
}
