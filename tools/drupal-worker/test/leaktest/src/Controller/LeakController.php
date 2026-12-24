<?php
namespace Drupal\leaktest\Controller;
use Drupal\Core\Batch\BatchBuilder;
use Drupal\Core\Url;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\Response;
class LeakController {
  public static array $contribCache = [];
  private function txt($s) { return new Response($s, 200, ['Content-Type' => 'text/plain', 'Cache-Control' => 'no-store']); }
  public static function op($n, &$context) { $context['results'][] = $n; }
  public static function finished($ok, $results) { \Drupal::messenger()->addStatus('Batch did ' . implode(',', $results)); }
  public function do($what) {
    switch ($what) {
      case 'exception': throw new \RuntimeException('controller exception');
      case 'error': return $this->txt(null_function_that_is_missing());
      case 'exit': $this->txt('sent, then exit')->send(); exit;
      case 'message': \Drupal::messenger()->addStatus('private message for ' . \Drupal::currentUser()->getAccountName()); return new RedirectResponse(Url::fromRoute('leaktest.do', ['what' => 'state'])->toString());
      case 'redirect': return new RedirectResponse('/en/recipes');
      case 'service': return $this->txt(get_class(\Drupal::service('leaktest.typeerror')));
      case 'dirty':
        // What careless contributed code does.
        ini_set('memory_limit', '300M'); set_time_limit(7); setlocale(LC_ALL, 'C'); date_default_timezone_set('Asia/Tokyo');
        set_error_handler(fn() => TRUE); libxml_use_internal_errors(TRUE); umask(0077); chdir('/'); mt_srand(1);
        self::$contribCache['user'] = \Drupal::currentUser()->getAccountName(); $GLOBALS['leaktest'] = 'x'; $GLOBALS['config']['system.site']['name'] = 'HACKED';
        drupal_register_shutdown_function([self::class, 'atShutdown']);
        \Drupal::lock()->acquire('leaktest', 300);
        \Drupal\Core\Database\Database::startLog('leaktest');
        return $this->txt('dirty');
      case 'state':
        return $this->txt(json_encode([
          'ini' => [ini_get('memory_limit'), ini_get('max_execution_time'), ini_get('display_errors')], 'locale' => setlocale(LC_ALL, 0), 'tz' => date_default_timezone_get(),
          'libxml' => libxml_use_internal_errors(), 'umask' => umask(), 'cwd' => str_replace(\Drupal::root(), 'ROOT', getcwd()), 'handler' => is_string($h = get_error_handler()) ? $h : 'other',
          'contrib' => self::$contribCache, 'global' => $GLOBALS['leaktest'] ?? NULL, 'site' => \Drupal::config('system.site')->get('name'),
          'shutdown' => \Drupal::state()->get('leaktest.shutdown', 0), 'lock' => \Drupal::lock()->lockMayBeAvailable('leaktest'), 'user' => \Drupal::currentUser()->id(),
          'dblog' => \Drupal\Core\Database\Database::getLog('leaktest'), 'trusted' => \Symfony\Component\HttpFoundation\Request::create('/x')->getHost(),
          'messages' => array_map('strval', array_merge(...array_values(\Drupal::messenger()->all()))), 'base' => $GLOBALS['base_url'],
        ], JSON_PRETTY_PRINT));
      case 'cron': \Drupal::service('cron')->run(); return $this->txt('cron ' . ini_get('max_execution_time'));
      case 'batch':
        $b = (new BatchBuilder())->setTitle('t')->setFinishCallback([self::class, 'finished']);
        foreach ([1, 2, 3] as $i) { $b->addOperation([self::class, 'op'], [$i]); }
        batch_set($b->toArray());
        return batch_process(Url::fromRoute('leaktest.do', ['what' => 'message']));
      case 'mail': return $this->txt(\Drupal\Core\Mail\MailFormatHelper::htmlToText('<a href="/a">x</a>'));
      case 'transaction': $GLOBALS['tx'] = \Drupal::database()->startTransaction(); return $this->txt('left a transaction open');
      case 'txwrite': $GLOBALS['tx'] = \Drupal::database()->startTransaction(); \Drupal::keyValue('leaktest')->set('tx', \Drupal::request()->query->get('v')); return $this->txt('written');
      case 'txread': return $this->txt((string) \Drupal::keyValue('leaktest')->get('tx'));
      case 'dbdirty':
        // Past the API of Drupal, so that the transaction manager knows nothing.
        $db = \Drupal::database()->getClientConnection();
        $mysql = \Drupal::database()->databaseType() === 'mysql';
        match (\Drupal::request()->query->get('k')) {
          'begin' => [$db->exec('BEGIN'), \Drupal::keyValue('leaktest')->set('raw', 'uncommitted')],
          'set' => $db->exec($mysql ? 'SET @leaktest = 1' : 'PRAGMA cache_size = 123'),
          'lock' => $mysql && $db->query("SELECT GET_LOCK('leaktest', 0)")->fetchAll(),
          'temp' => $db->exec('CREATE TEMPORARY TABLE leaktest_tmp (a INT)'),
        };
        return $this->txt('dirty');
      case 'dbstate':
        $db = \Drupal::database()->getClientConnection();
        $mysql = \Drupal::database()->databaseType() === 'mysql';
        try { $db->query('SELECT 1 FROM leaktest_tmp')->fetchAll(); $temp = TRUE; } catch (\PDOException) { $temp = FALSE; }
        return $this->txt(json_encode([
          'raw' => \Drupal::keyValue('leaktest')->get('raw'), 'in transaction' => $db->inTransaction(), 'temporary table' => $temp,
          'set' => $db->query($mysql ? 'SELECT @leaktest' : 'PRAGMA cache_size')->fetchAll(\PDO::FETCH_NUM),
          'lock is free' => $mysql ? $db->query("SELECT IS_FREE_LOCK('leaktest')")->fetchColumn() : NULL,
        ]));
      case 'mem': return $this->txt(round(memory_get_usage() / 1048576, 2));
    }
    return ['#markup' => 'leaktest ' . $what];
  }
  public static function atShutdown() { \Drupal::state()->set('leaktest.shutdown', \Drupal::state()->get('leaktest.shutdown', 0) + 1); }
}
