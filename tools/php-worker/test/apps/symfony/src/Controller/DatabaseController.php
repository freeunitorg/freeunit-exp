<?php

namespace App\Controller;

use App\Held;
use Doctrine\DBAL\Connection;
use Doctrine\DBAL\Platforms\PostgreSQLPlatform;
use Symfony\Component\HttpFoundation\JsonResponse;
use Symfony\Component\Routing\Attribute\Route;

require_once __DIR__ . '/../../database.php';

class DatabaseController {

  public function __construct(private Connection $db) {
  }

  /** A service that keeps the PDO object itself. */
  #[Route('/db/held', priority: 1)]
  public function held(Held $held): JsonResponse {
    return new JsonResponse($held->pdo->query('SELECT 1')->fetchAll());
  }

  #[Route('/db/{what}')]
  public function probe(string $what): JsonResponse {
    $found = probeDatabase(
      $what,
      $this->db->getDatabasePlatform() instanceof PostgreSQLPlatform,
      fn($sql) => $this->db->executeStatement($sql),
      fn($sql) => $this->db->fetchAllAssociative($sql),
      fn() => $this->db->beginTransaction(),
    );
    return new JsonResponse([...$found, $what === 'state' ? $this->db->getTransactionNestingLevel() : 0]);
  }

}
