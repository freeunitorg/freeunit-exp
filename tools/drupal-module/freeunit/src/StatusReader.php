<?php

declare(strict_types=1);

namespace Drupal\freeunit;

/**
 * Reads the statistics of FreeUnit from its status socket or from a file.
 *
 * It never reads from the control socket. Whoever reaches that socket can
 * replace the whole configuration of the server, so a site must not have it.
 */
class StatusReader {

  /**
   * The largest answer or file that is read, in bytes.
   */
  protected const int MAX = 4194304;

  /**
   * Reads the statistics.
   *
   * @param string $source
   *   The status socket as "unix:/path/to/status.sock", or the path of a file
   *   with the answer to GET /status.
   *
   * @return array{time: int, data: array}
   *   When the numbers were taken, and the numbers.
   *
   * @throws \RuntimeException
   *   If there are no usable numbers.
   */
  public function read(string $source): array {
    if (str_starts_with($source, 'unix:')) {
      $socket = substr($source, 5);
      [$code] = $this->request($socket, '/config');
      if ($code !== 404) {
        throw new \RuntimeException($code === 200
          ? 'This is the control socket. The site can change the server through it: take the access away and use the status socket (--status) or a file.'
          : "This does not look like the status socket: /config was answered with $code.");
      }
      [$code, $body] = $this->request($socket, '/status');
      if ($code !== 200) {
        throw new \RuntimeException("The status socket answered with $code.");
      }
      $time = time();
    }
    else {
      // A long-lived process must not see the time of an earlier read.
      clearstatcache(TRUE, $source);
      $body = is_file($source) ? @file_get_contents($source, length: self::MAX) : FALSE;
      if ($body === FALSE) {
        throw new \RuntimeException('The status file cannot be read.');
      }
      $time = (int) filemtime($source);
    }

    $data = json_decode($body, TRUE);
    if (!is_array($data) || !is_array($data['applications'] ?? NULL) || !is_array($data['connections'] ?? NULL)) {
      throw new \RuntimeException('The answer is not the status of FreeUnit.');
    }
    return ['time' => $time, 'data' => $data];
  }

  /**
   * Sends a GET request to a UNIX socket.
   *
   * @return array{int, string}
   *   The status code and the body.
   */
  protected function request(string $socket, string $path): array {
    $body = '';
    $handle = curl_init('http://localhost' . $path);
    curl_setopt_array($handle, [
      CURLOPT_UNIX_SOCKET_PATH => $socket,
      CURLOPT_TIMEOUT => 5,
      CURLOPT_PROXY => '',
      CURLOPT_WRITEFUNCTION => static function ($handle, string $part) use (&$body): int {
        $body .= $part;
        return strlen($body) > self::MAX ? 0 : strlen($part);
      },
    ]);
    $ok = curl_exec($handle);
    if (strlen($body) > self::MAX) {
      throw new \RuntimeException('The answer of the status socket is too large.');
    }
    if (!$ok) {
      throw new \RuntimeException('The status socket does not answer: ' . curl_error($handle));
    }
    return [curl_getinfo($handle, CURLINFO_RESPONSE_CODE), $body];
  }

}
