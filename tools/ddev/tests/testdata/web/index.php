<?php
// Test front controller: shows which server ran it and what it was asked.
header('Content-Type: text/plain');
echo 'server=', $_SERVER['SERVER_SOFTWARE'] ?? 'unknown', "\n";
echo 'sapi=', PHP_SAPI, "\n";
echo 'php=', PHP_MAJOR_VERSION, '.', PHP_MINOR_VERSION, "\n";
echo 'script=', $_SERVER['SCRIPT_NAME'] ?? '', "\n";
echo 'uri=', $_SERVER['REQUEST_URI'] ?? '', "\n";
echo 'path_info=', $_SERVER['PATH_INFO'] ?? '', "\n";
echo 'https=', $_SERVER['HTTPS'] ?? 'off', "\n";
echo 'remote_addr=', $_SERVER['REMOTE_ADDR'] ?? '', "\n";
echo 'is_ddev_project=', getenv('IS_DDEV_PROJECT') ?: '', "\n";
echo 'xdebug=', extension_loaded('xdebug') ? 'on' : 'off', "\n";
