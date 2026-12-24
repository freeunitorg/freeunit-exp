<?php

/**
 * @file
 * A small application for classic mode that leaks in every way it can.
 */

final class Cart {
  public static array $items = [];
  public static ?string $user = NULL;
}

function hits(): int {
  static $n = 0;
  return ++$n;
}

function serve(): void {
  global $title;
  session_start();
  if (isset($_GET['user'])) {
    Cart::$user = $_SESSION['user'] = $_GET['user'];
    Cart::$items[] = 'book';
    $title = 'private';
    date_default_timezone_set('Asia/Tokyo');
    ini_set('precision', '5');
    setlocale(LC_ALL, 'C.UTF-8');
    chdir('/');
    putenv('FU_USER=' . $_GET['user']);
    set_error_handler(fn() => TRUE);
  }
  $handler = set_error_handler(NULL);
  restore_error_handler();
  header('Content-Type: text/plain');
  echo json_encode([
    'session' => $_SESSION['user'] ?? NULL,
    'visits' => $_SESSION['n'] = ($_SESSION['n'] ?? 0) + 1,
    // A big answer goes through the shared memory of the process.
    'pad' => str_repeat('x', 30000),
  ]), "\n", json_encode([
    'user' => Cart::$user,
    'items' => count(Cart::$items),
    'title' => $title,
    'hits' => hits(),
    'zone' => date_default_timezone_get(),
    'pi' => (string) M_PI,
    'locale' => setlocale(LC_ALL, 0),
    'directory' => getcwd() === '/',
    'env' => getenv('FU_USER'),
    'handler' => $handler !== NULL,
    'script' => $_SERVER['SCRIPT_NAME'],
    'post' => $_POST,
  ]), "\n";
}
