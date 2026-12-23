<?php

/**
 * @file
 * handoff.php: what Reloader leaves for the next process. Needs no Drupal.
 *
 * php handoff.php; the exit code is 1 when a check fails.
 */

require __DIR__ . '/../Reloader.php';

$root = sys_get_temp_dir() . '/handoff-' . getmypid();
mkdir("$root/modules", 0700, TRUE);
mkdir("$root/real");
// As a developer often has it. PHP lists a loaded file by its real path.
symlink("$root/real", "$root/modules/m");
$php = "$root/modules/m/A.php";
$info = "$root/modules/m/m.info.yml";
file_put_contents($php, "<?php\nclass A {}\n");
file_put_contents($info, "name: M\n");
touch($php, time() - 100);
touch($info, time() - 100);

$bad = 0;
$ok = function (string $what, bool $pass) use (&$bad) {
  echo $pass ? 'ok     ' : 'FAILED ', $what, "\n";
  $bad += !$pass;
};
$new = fn() => new Reloader($root, new stdClass(), 'custom');
$check = fn(Reloader $r) => (fn() => $this->check())->call($r);
$decide = fn(Reloader $r) => (fn() => $this->decide())->call($r);
$load = fn(Reloader $r) => (fn() => $this->php[realpath($php)] = $this->fingerprint($php))->call($r);

// The file changes after check() has looked at the loaded files and before it
// scans the directories: only the scan sees the edit.
$r = $new();
$load($r);
file_put_contents($php, "<?php\nclass A { function x() {} }\n");
touch($php, time() - 50);
$load($r);
[$leave, $ops] = $check($r);
$ok('an edit that only the scan sees: a loaded file still ends the process', $leave && isset($ops['container']));

// A class and an .info.yml file change together: the next process must do all.
$r = $new();
$load($r);
$decide($r);
file_put_contents($php, "<?php\nclass A { function y() {} }\n");
touch($php, time() - 40);
file_put_contents($info, "name: M2\n");
touch($info, time() - 40);
[$leave] = $decide($r);
$ok('class and .info.yml: the process ends', $leave);
$next = $new();
[$leave, $ops] = $decide($next);
$ok('the next process stays and resets the lists of extensions', !$leave && isset($ops['info'], $ops['container']));
[$leave, $ops] = $decide($next);
$ok('and does so once', !$leave && !$ops);

// Three warm processes, one edit; only the first has loaded the class. The
// others rebuild in place and save their state after it.
$a = $new();
$b = $new();
$load($a);
file_put_contents($php, "<?php\nclass A { function z() {} }\n");
touch($php, time() - 30);
[$leave] = $decide($a);
[$stay, $ops] = $decide($b);
$ok('a sibling that has not loaded the class rebuilds by itself', $leave && !$stay && isset($ops['container']));

array_map('unlink', [$php, $info, (fn() => $this->state)->call($a)]);
unlink("$root/modules/m");
rmdir("$root/real");
rmdir("$root/modules");
rmdir($root);
exit((int) ($bad > 0));
