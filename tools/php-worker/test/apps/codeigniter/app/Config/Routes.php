<?php

use CodeIgniter\Router\RouteCollection;

/** @var RouteCollection $routes */
$routes->get('/', 'Home::index');
$routes->match(['GET', 'POST'], 'state', 'Probe::state');
$routes->get('rename', 'Probe::rename');
$routes->get('page', 'Probe::page');
$routes->get('go', 'Probe::go');
$routes->get('boom', 'Probe::boom');
$routes->get('db/(:segment)', 'Database::probe/$1');
