<?php

declare(strict_types=1);

namespace Drupal\Tests\labdbg\Kernel;

use Drupal\Component\Utility\Html;
use Drupal\KernelTests\KernelTestBase;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\Attributes\TestWith;

/**
 * Every kind of outcome, and proofs that no state passes from test to test.
 */
#[RunTestsInSeparateProcesses]
class OutcomeTest extends KernelTestBase {

  protected static $modules = ['system', 'user'];

  public function testFails(): void {
    $this->assertSame(1, 2);
  }

  public function testErrors(): void {
    throw new \RuntimeException('error on purpose');
  }

  public function testFatal(): void {
    eval('class A1 {} ; class A1 {}');
  }

  public function testExits(): void {
    exit(3);
  }

  public function testKilled(): void {
    posix_kill(posix_getpid(), SIGKILL);
  }

  public function testStderr(): void {
    file_put_contents('php://stderr', "noise\n");
    $this->assertTrue(TRUE);
  }

  public function testOutput(): void {
    print 'unexpected output';
    $this->assertTrue(TRUE);
  }

  public function testSkipped(): void {
    $this->markTestSkipped('on purpose');
  }

  public function testDeprecation(): void {
    @trigger_error('labdbg is deprecated on purpose', E_USER_DEPRECATED);
    $this->assertTrue(TRUE);
  }

  /**
   * Fails if anything of the other data set is still there.
   */
  #[TestWith(['a'])]
  #[TestWith(['b'])]
  #[TestWith(['c'])]
  public function testNoLeak(string $name): void {
    static $calls = 0;
    $this->assertSame(1, ++$calls);
    $this->assertArrayNotHasKey('labdbg', $GLOBALS);
    $this->assertFalse(defined('LABDBG'));
    $this->assertFalse(getenv('LABDBG'));
    $this->assertFalse(function_exists('labdbg_function'));
    $this->assertSame('x', Html::getUniqueId('x'));
    $this->assertNotSame('77', ini_get('precision'));
    $this->assertEqualsWithDelta(microtime(TRUE), $_SERVER['REQUEST_TIME_FLOAT'], 20);
    $GLOBALS['labdbg'] = $name;
    define('LABDBG', $name);
    putenv('LABDBG=1');
    ini_set('precision', '77');
    eval('function labdbg_function() {}');
  }

  /**
   * Same number in two tests means that forks share the random seed.
   */
  #[TestWith([1])]
  #[TestWith([2])]
  public function testRandom(int $i): void {
    $file = sys_get_temp_dir() . '/labdbg.rand';
    $now = (string) mt_rand();
    $last = $i === 1 ? '' : file_get_contents($file);
    file_put_contents($file, $now);
    $this->assertNotSame($last, $now);
  }

  /**
   * A file that changes within a second must be read anew.
   */
  #[TestWith([1])]
  #[TestWith([2])]
  public function testRewrittenFile(int $i): void {
    $file = sys_get_temp_dir() . '/labdbg.inc.php';
    foreach ([1, 2, 3] as $n) {
      file_put_contents($file, "<?php return '$i-$n';");
      $this->assertSame("$i-$n", include $file);
    }
  }

}
