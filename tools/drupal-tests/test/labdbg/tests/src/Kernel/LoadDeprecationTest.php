<?php

declare(strict_types=1);

namespace Drupal\Tests\labdbg\Kernel;

use Drupal\KernelTests\KernelTestBase;
use Drupal\labdbg\OldThing;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\Attributes\TestWith;

/**
 * Each test loads a class that reports a deprecation: each must report it.
 */
#[RunTestsInSeparateProcesses]
class LoadDeprecationTest extends KernelTestBase {

  #[TestWith([1])]
  #[TestWith([2])]
  #[TestWith([3])]
  public function testLoad(int $i): void {
    $this->assertInstanceOf(OldThing::class, new OldThing());
  }

}
