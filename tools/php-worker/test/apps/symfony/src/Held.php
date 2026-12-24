<?php

namespace App;

use Doctrine\DBAL\Connection;

/** Symfony's handler of sessions in PDO can be set up like this. */
class Held {

  public \PDO $pdo;

  public function __construct(Connection $db) {
    $this->pdo = $db->getNativeConnection();
  }

}
