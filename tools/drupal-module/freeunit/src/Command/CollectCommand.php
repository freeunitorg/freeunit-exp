<?php

declare(strict_types=1);

namespace Drupal\freeunit\Command;

use Drupal\freeunit\Collector;
use Symfony\Component\Console\Attribute\AsCommand;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Style\SymfonyStyle;

/**
 * Fetches the data of the FreeUnit panels.
 */
#[AsCommand(
  name: 'freeunit:collect',
  description: 'Fetch the data of the FreeUnit panels.',
)]
class CollectCommand {

  public function __construct(protected Collector $collector) {}

  /**
   * Fetches the data; the command fails if one source cannot be read.
   */
  public function __invoke(SymfonyStyle $io): int {
    $result = $this->collector->collect();
    if (!$result) {
      $io->error('No source is set. See the README of the module.');
      return Command::FAILURE;
    }
    foreach ($result as $name => $error) {
      $io->writeln("$name: " . ($error ?? 'ok'));
    }
    return array_filter($result) ? Command::FAILURE : Command::SUCCESS;
  }

}
