<?php

declare(strict_types=1);

namespace Drupal\Tests\labdbg\Functional;

use Drupal\Tests\BrowserTestBase;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\Attributes\TestWith;

/**
 * Outcomes and isolation of functional tests.
 */
#[RunTestsInSeparateProcesses]
class OutcomeTest extends BrowserTestBase {

  protected static $modules = ['node', 'user'];
  protected $defaultTheme = 'stark';

  public function testFails(): void {
    $this->drupalGet('user/login');
    $this->assertSession()->pageTextContains('This text is not there');
  }

  public function testRootLogin(): void {
    // Needs the password of user 1.
    $this->drupalLogin($this->rootUser);
    $this->assertLessThan(60, time() - (int) \Drupal::state()->get('install_time'));
  }

  /**
   * Fails if the site of another data set shines through.
   */
  #[TestWith(['a'])]
  #[TestWith(['b'])]
  #[TestWith(['c'])]
  public function testNoLeak(string $name): void {
    $this->assertNull(\Drupal::state()->get('labdbg'));
    $this->assertSame('Drupal', $this->config('system.site')->get('name'));
    $this->assertFalse(\Drupal::moduleHandler()->moduleExists('block'));
    $this->assertFileDoesNotExist('public://labdbg.txt');
    $this->assertStringContainsString($this->siteDirectory, \Drupal::service('router.route_provider')->getRouteByName('system.css_asset')->getPath());
    $this->drupalCreateContentType(['type' => 'page']);
    $this->assertEquals(1, $this->drupalCreateNode()->id());
    \Drupal::state()->set('labdbg', $name);
    file_put_contents('public://labdbg.txt', $name);
    $this->config('system.site')->set('name', "Site $name")->save();
    \Drupal::service('module_installer')->install(['block']);
    $this->drupalGet('user/login');
    $this->assertSession()->titleEquals("Log in | Site $name");
  }

}
