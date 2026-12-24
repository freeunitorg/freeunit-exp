<?php

/**
 * @file
 * Tests of the parts and of "fu-worker init". They need no server:
 *
 *   php test/parts.php
 */

use FreeUnit\Worker\{Audit, Databases, Environment, Front, Globals, Limits, Loop, Part, Reload, Statics};

require dirname(__DIR__) . '/autoload.php';

error_reporting(E_ALL);
ini_set('error_log', $log = tempnam(sys_get_temp_dir(), 'fu-log'));

/** The server's function: it only calls the handler. */
function unit_handle_request(callable $handler): bool {
  $handler();
  return TRUE;
}

/** The server's function: it only records what it is asked for. */
function unit_reset_statics(array $prefixes, array $keep = []): int {
  $GLOBALS['asked'] = [$prefixes, $keep];
  return 0;
}

final class Shop {
  public static array $items = ['boot'];
  public static ?string $user = NULL;
  public static int $kept = 0;
  public static self $typed;
}

$failed = 0;
function same(string $what, mixed $expected, mixed $actual): void {
  global $failed;
  if ($expected !== $actual) {
    $failed++;
    echo "FAILED: $what: ", json_encode($expected), ' expected, got ', json_encode($actual), "\n";
  }
}

/** Runs $first as one request, then returns what $second sees in the next one. */
function requests(array $parts, callable $first, callable $second): mixed {
  $loop = new Loop($parts);
  $seen = NULL;
  $loop->handle($first);
  $loop->handle(function () use (&$seen, $second) {
    $seen = $second();
  });
  return $seen;
}

// Environment: everything that classic mode puts back.
$boot = set_error_handler(fn() => FALSE);
$look = fn() => [
  ini_get('precision'), date_default_timezone_get(), umask(), getcwd(), getenv('FU_NEW'), getenv('FU_OLD'), getenv('FU_GONE'),
  libxml_use_internal_errors(), mb_internal_encoding(), error_get_last(), set_error_handler(NULL), restore_error_handler(),
];
putenv('FU_OLD=1');
putenv('FU_GONE=1');
$before = $look();
$dirty = function () {
  ini_set('precision', '5');
  date_default_timezone_set('Asia/Tokyo');
  umask(0);
  chdir('/');
  putenv('FU_NEW=1');
  putenv('FU_OLD=2');
  putenv('FU_GONE');
  libxml_use_internal_errors(TRUE);
  mb_internal_encoding('ISO-8859-1');
  @trigger_error('left behind');
  set_error_handler(fn() => TRUE);
  set_error_handler(fn() => TRUE);
  mt_srand(1);
};
same('Environment', $before, requests([new Environment()], $dirty, $look));
$keep = requests([new Environment(keep: ['prec'])], $dirty, fn() => [ini_get('precision'), date_default_timezone_get()]);
same('Environment keeps a named setting', ['5', $before[1]], $keep);
ini_set('precision', '14');
mt_srand(1);
$guess = mt_rand();
same('the seed of mt_rand() is not kept', FALSE, $guess === requests([new Environment()], fn() => mt_srand(1), fn() => mt_rand()));
$popped = requests([new Environment()], fn() => restore_error_handler(), fn() => [set_error_handler(NULL), restore_error_handler()][0]);
same('a handler that a request took away is back', $before[10], $popped);

// Statics: back to the value after the start, not to the declared one.
Shop::$items = ['boot', 'config'];
$shop = requests([new Statics(['Shop'], keep: ['Shop::kept', 'Visits'])], function () {
  Shop::$items[] = 'book';
  Shop::$user = 'alice';
  Shop::$kept = 1;
  Shop::$typed = new Shop();
  eval('final class ShopLate { public static int $n = 0; }');
  ShopLate::$n = 7;
}, fn() => [Shop::$items, Shop::$user, Shop::$kept, ShopLate::$n]);
same('Statics', [['boot', 'config'], NULL, 1, 0], $shop);
same('Statics: the server gets names of functions only', [['Shop'], ['visits' => TRUE]], $asked);
same('a typed property without a default is named', TRUE, str_contains(file_get_contents($log), 'Shop::$typed has a type and no default value'));

// Globals.
$title = 'boot';
$globals = requests([new Globals()], function () {
  global $title, $secret;
  $title = 'private';
  $secret = 'x';
}, fn() => [$GLOBALS['title'], isset($GLOBALS['secret'])]);
same('Globals', ['boot', FALSE], $globals);

// Front.
$_SERVER['SCRIPT_NAME'] = '/worker.php';
same('Front', ['/index.php', '/index.php', '/srv/index.php'], requests([new Front('/srv/index.php')], fn() => 0, fn() => [$_SERVER['SCRIPT_NAME'], $_SERVER['PHP_SELF'], $_SERVER['SCRIPT_FILENAME']]));

// Limits: the call after the last request returns FALSE and serves nothing.
$loop = new Loop([new Limits(requests: 2)]);
$served = 0;
$loop->run(function () use (&$served) {
  $served++;
});
same('Limits: requests', 2, $served);
ini_set('memory_limit', '256M');
$loop = new Loop([new Limits(memory: 0.1)]);
$loop->handle(function () use (&$big) {
  $big = str_repeat('x', 40 << 20);
});
same('Limits: memory', FALSE, $loop->handle(fn() => 0));
unset($big);
// An answer 500 ends the process, other errors are meant.
foreach ([[500, TRUE, FALSE], [500, FALSE, TRUE], [503, TRUE, TRUE]] as [$status, $errors, $goesOn]) {
  $loop = new Loop([new Limits(errors: $errors)]);
  $loop->handle(fn() => http_response_code($status));
  same("Limits: $status", $goesOn, $loop->handle(fn() => http_response_code(200)));
}

// Databases: closes after the start and after each request, or the process ends.
$closed = 0;
$loop = new Loop([new Databases(function () use (&$closed) {
  if (++$closed === 3) {
    throw new RuntimeException('lost');
  }
})]);
same('Databases', [TRUE, 1, TRUE, 2, FALSE, 3], [
  $loop->handle(fn() => 0), $closed, $loop->handle(fn() => 0), $closed, $loop->handle(fn() => 0), $closed,
]);
same('Databases: reason', 'cannot close a database connection: lost', $loop->leave);

// Reload: a changed, a new and a removed file each end the process.
$dir = sys_get_temp_dir() . '/fu-app-' . getmypid();
mkdir("$dir/views", recursive: TRUE);
file_put_contents("$dir/code.php", '<?php return 1;');
file_put_contents("$dir/views/a.txt", 'a');
require "$dir/code.php";
$_SERVER['REQUEST_URI'] = '//evil.example/x?y=1';
$answers = function (?callable $edit) use ($dir): array {
  $served = 0;
  $loop = new Loop([new Reload($dir, ['views', 'missing'])]);
  $app = function () use (&$served) {
    $served++;
  };
  $loop->handle($app);
  $edit && $edit();
  $loop->handle($app);
  return [$served, $loop->leave];
};
same('Reload: nothing changed', [2, NULL], $answers(NULL));
same('Reload: code', [1, 'changed code.php'], $answers(fn() => file_put_contents("$dir/code.php", '<?php return 2;')));
same('Reload: a new template', [1, 'changed views/b.txt'], $answers(fn() => file_put_contents("$dir/views/b.txt", 'b')));
same('Reload: a removed template', [1, 'changed views/b.txt'], $answers(fn() => unlink("$dir/views/b.txt")));
same('Reload: touch is no change', [2, NULL], $answers(fn() => touch("$dir/code.php", time() + 5)));

// Audit names each place that kept something.
$audit = "$dir/audit.log";
$loop = new Loop([new Audit($audit, ['Shop'])]);
$counter = function () {
  static $n = 0;
  return ++$n;
};
function visits(): int {
  static $n = 0;
  return ++$n;
}
foreach (['alice', 'bob', 'carol'] as $user) {
  $loop->handle(function () use ($user) {
    Shop::$user = $user;
    visits();
    ini_set('precision', (string) strlen($user));
  });
}
$loop->handle(fn() => 0);
$names = array_unique(array_map(fn($line) => explode("\t", $line)[1], file($audit)));
same('Audit', [], array_diff(['Shop::$user', 'visits() static $n', 'ini precision'], $names));

// A part can answer itself, and install() gives frameworks their function.
$own = new class extends Part {

  public function before(Loop $loop): bool {
    return FALSE;
  }

};
$reached = FALSE;
Loop::install([$own]);
frankenphp_handle_request(function () use (&$reached) {
  $reached = TRUE;
});
same('a part that answers stops the request', FALSE, $reached);

// fu-worker: what it makes for each kind of application is valid PHP and JSON.
$tool = escapeshellarg(PHP_BINARY) . ' ' . escapeshellarg(dirname(__DIR__) . '/bin/fu-worker');
$run = function (string $args) use ($tool): array {
  exec("$tool $args 2>&1", $out, $code);
  return [$code, implode("\n", $out)];
};
$make = function (string $name, array $packages, array $files) use ($dir): string {
  foreach ($files + ['public/index.php' => '<?php'] as $file => $text) {
    is_dir(dirname("$dir/$name/$file")) || mkdir(dirname("$dir/$name/$file"), recursive: TRUE);
    file_put_contents("$dir/$name/$file", $text);
  }
  $lock = array_map(fn($n, $v) => ['name' => $n, 'version' => $v], array_keys($packages), $packages);
  file_put_contents("$dir/$name/composer.lock", json_encode(['packages' => $lock]));
  return "$dir/$name";
};
$accepted = [
  'symfony' => [['symfony/framework-bundle' => 'v7.4.1', 'symfony/runtime' => 'v7.4.0'], []],
  'laravel' => [['laravel/framework' => 'v13.1.0', 'laravel/octane' => 'v2.20.0'], []],
  'codeigniter' => [['codeigniter4/framework' => 'v4.7.0'], ['public/frankenphp-worker.php' => '<?php']],
  'own' => [[], []],
];
foreach ($accepted as $name => [$packages, $files]) {
  $app = $make($name, $packages, $files);
  same("$name: detect", 0, strpos($run("detect $app")[1], $name));
  same("$name: init", 0, $run("init $app --classic")[0]);
  exec(escapeshellarg(PHP_BINARY) . " -l $app/public/worker.php 2>&1", $out, $code);
  same("$name: worker.php compiles", 0, $code);
  $config = json_decode(file_get_contents("$app/unit.json"), TRUE);
  same("$name: unit.json", [TRUE, 'worker.php'], [$config['applications']['worker']['worker'], $config['applications']['worker']['script']]);
  same("$name: init does not overwrite", 1, $run("init $app")[0]);
}
$refused = [
  'symfony-old' => [['symfony/framework-bundle' => 'v6.4.1', 'symfony/runtime' => 'v6.4.0'], [], 'symfony/runtime:>=7.4'],
  'laravel-bare' => [['laravel/framework' => 'v13.1.0'], [], 'composer require laravel/octane'],
  'codeigniter-bare' => [['codeigniter4/framework' => 'v4.7.0'], [], 'worker:install'],
  'drupal' => [['drupal/core' => '12.0.0', 'symfony/runtime' => 'v8.0.0'], [], 'tools/drupal-worker'],
  'wordpress' => [[], ['public/wp-blog-header.php' => '<?php'], 'refused'],
];
foreach ($refused as $name => [$packages, $files, $hint]) {
  [$code, $text] = $run('init ' . $make($name, $packages, $files));
  same("$name: refused with a hint", [1, TRUE, FALSE], [$code, str_contains($text, $hint), is_file("$dir/$name/public/worker.php")]);
}

exec('rm -rf ' . escapeshellarg($dir));
unlink($log);
echo $failed ? "$failed failed\n" : "all passed\n";
exit($failed ? 1 : 0);
