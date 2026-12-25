<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// What one opening of AIO's page needs (aps-conecta.sh, «abrir»), made anew each time. In <folder>, for page.Caddyfile:
// the hash of the link's secret, AIO's token and, when it stands for as long as the page, the suite's certificate with
// its key, which come on standard input. On standard output, one `key=value` per line: the link's secret, a free port,
// the server's address on its network and whether the suite's name has its certificate.
// Usage: opening.php <folder> <AIO's configuration.json> <seconds the page stays open>

declare(strict_types=1);

[, $folder, $configuration, $seconds] = $argv;

// 48 bytes with the user's name, so the Basic login has no padding: 64 letters and digits.
$secret = bin2hex(random_bytes(22));
file_put_contents("$folder/hash", password_hash($secret, PASSWORD_BCRYPT, ['cost' => 4]));

$config = json_decode((string)file_get_contents($configuration), true, 512, JSON_THROW_ON_ERROR);
file_put_contents("$folder/token", $config['AIO_TOKEN'] ?? '');

$bundle = (string)stream_get_contents(STDIN);
$certificate = openssl_x509_parse($bundle);
$named = $certificate !== false
	&& $certificate['validTo_time_t'] > time() + (int)$seconds
	&& openssl_x509_check_private_key($bundle, $bundle);
mkdir("$folder/certs");
if ($named) {
	file_put_contents("$folder/certs/suite.pem", $bundle);
}

// The kernel gives a port nothing uses. The address is the default route's, as the Provisionador's links use it
// (lan_ip); no packet is sent.
$free = stream_socket_server('tcp://0.0.0.0:0');
$route = @stream_socket_client('udp://192.0.2.1:9');

echo 'key=', base64_encode("aps:$secret"), "\n";
echo 'port=', substr((string)strrchr((string)stream_socket_get_name($free, false), ':'), 1), "\n";
echo 'address=', $route === false ? '127.0.0.1' : strtok((string)stream_socket_get_name($route, false), ':'), "\n";
echo 'named=', $named ? 'yes' : '', "\n";
