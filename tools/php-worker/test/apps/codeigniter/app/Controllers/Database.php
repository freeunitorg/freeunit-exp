<?php

namespace App\Controllers;

class Database extends BaseController
{
    public function probe(string $what)
    {
        require_once ROOTPATH . 'database.php';
        $db    = db_connect();
        $found = probeDatabase(
            $what,
            $db->DBDriver === 'Postgre',
            static fn ($sql) => $db->simpleQuery($sql) ?: throw new \RuntimeException($sql),
            static fn ($sql) => $db->query($sql)->getResultArray(),
            static fn () => $db->transBegin(),
        );

        return $this->response->setJSON([...$found, $what === 'state' ? $db->transDepth : 0, $db->transStatus()]);
    }
}
