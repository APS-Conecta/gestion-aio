<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// What «sudo aps-conecta» needs to know of the suite, one `key=value` per line, read by AIO's own classes from its
// configuration volume: the name, the time zone, the files' and backup's places, the last backup, and each container AIO
// would run.

declare(strict_types=1);

require '/var/www/docker-aio/php/vendor/autoload.php';

$services = \AIO\DependencyInjection::GetContainer();
$config = $services->get(\AIO\Data\ConfigurationManager::class);
$definitions = $services->get(\AIO\ContainerDefinitionFetcher::class);

$last = $config->getLastBackupTime();
$at = $last === '' ? false : strtotime($last);

echo 'domain=', $config->domain, "\n";
echo 'timezone=', $config->timezone, "\n";
echo 'files=', $config->nextcloudDatadirMount, "\n";
echo 'backup=', $config->borgBackupHostLocation ?: $config->borgRemoteRepo, "\n";
echo 'backup_time=', $last, "\n";
echo 'backup_age_hours=', $at === false ? '' : intdiv(time() - $at, 3600), "\n";

// From AIO's top container through its dependencies, as AIO starts the suite.
$queue = ['nextcloud-aio-apache'];
$seen = [];
while ($queue !== []) {
	$id = array_shift($queue);
	if (isset($seen[$id])) {
		continue;
	}
	$seen[$id] = true;
	echo 'container=', $id, "\n";
	array_push($queue, ...$definitions->GetContainerById($id)->dependsOn);
}
