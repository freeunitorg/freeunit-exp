<?php
/* The application of tools/app.py. */
switch ($_GET['do'] ?? '') {
case 'info':
    header('Content-Type: application/json');
    header('X-Two: a');
    header('X-Two: b', false);
    echo json_encode([
        'protocol' => $_SERVER['SERVER_PROTOCOL'], 'https' => $_SERVER['HTTPS'] ?? '',
        'method' => $_SERVER['REQUEST_METHOD'], 'uri' => $_SERVER['REQUEST_URI'],
        'host' => $_SERVER['HTTP_HOST'] ?? null, 'addr' => $_SERVER['REMOTE_ADDR'],
        'cookies' => $_COOKIE, 'get' => $_GET, 'post' => $_POST, 'test' => $_SERVER['HTTP_X_TEST'] ?? null,
    ]);
    break;
case 'hash':                                   /* the body as the application sees it */
    $b = file_get_contents('php://input');
    echo strlen($b), ' ', md5($b), "\n";
    break;
case 'big':                                    /* n bytes that depend on their place */
    $n = (int) $_GET['n'];
    for ($i = 0; $n > 0; $i++) {
        $s = str_pad(dechex($i), 1024, '.');
        echo substr($s, 0, min($n, 1024));
        $n -= 1024;
    }
    break;
case 'slow':                                   /* the answer comes in parts */
    for ($i = 0; $i < 5; $i++) {
        echo "part $i\n";
        flush();
        usleep(200000);
    }
    break;
case 'ignore':                                 /* does not read the body */
    echo "ignored\n";
    break;
case 'exit':
    http_response_code(503);
    break;
default:
    echo "hello\n";
}
