<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// What «sudo aps-conecta» needs to know of the suite, one `key=value` per line, read by AIO's own classes from its
// configuration volume: the name, the time zone, the files' and backup's places, the last backup, each container AIO
// would run, and what to say of the Entrance when another program takes the suite away from whoever comes by a VPN.

declare(strict_types=1);

require '/var/www/docker-aio/php/vendor/autoload.php';

$services = \AIO\DependencyInjection::GetContainer();
$config = $services->get(\AIO\Data\ConfigurationManager::class);

$last = $config->getLastBackupTime();
$at = $last === '' ? false : strtotime($last);

echo 'domain=', $config->domain, "\n";
echo 'timezone=', $config->timezone, "\n";
echo 'files=', $config->nextcloudDatadirMount, "\n";
echo 'backup=', $config->borgBackupHostLocation ?: $config->borgRemoteRepo, "\n";
echo 'backup_time=', $last, "\n";
echo 'backup_age_hours=', $at === false ? '' : intdiv(time() - $at, 3600), "\n";

$suite = $services->get(\AIO\Controller\ApsSuiteController::class);
foreach (array_keys($suite->SuiteContainers()) as $id) {
	echo 'container=', $id, "\n";
}
$entrance = $suite->Entrance();
echo 'apart=', $entrance['apart'] ? $entrance['shares'] : '', "\n";
