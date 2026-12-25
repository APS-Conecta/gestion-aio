<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The digest the registry has now for an image's tag, by the check AIO's own page makes for an update; it fails when the
// registry does not say.
// Usage: php ChannelDigest.php <image> <tag>

declare(strict_types=1);

require __DIR__ . '/../../vendor/autoload.php';

$digest = \AIO\DependencyInjection::GetContainer()->get(\AIO\Docker\DockerActionManager::class)->GetLatestDigestOfTag($argv[1], $argv[2]);
if ($digest === null) {
    exit(1);
}
echo $digest, "\n";
