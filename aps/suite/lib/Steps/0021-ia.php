<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\BackgroundJob\SetUpIa;
use OCA\ApsSuite\LocalAi;
use OCA\ApsSuite\Migration\Settings;
use OCP\BackgroundJob\IJobList;
use OCP\Server;

// «IA»'s connector and contract, from the choice the install hands over once its engine runs (../LocalAi.php). It
// always answers false, so every run follows the server and the release's Model list. In maintenance mode the engine may
// not have started yet, and a Model's download would hold Nextcloud's update: a job does it once Nextcloud is up.
return static function (Settings $settings): bool {
	if ($settings->answer('ia', '') === '' || !$settings->appEnabled(LocalAi::CONNECTOR) || !$settings->appEnabled('ia')) {
		return false;
	}
	// First, so nobody else uses «IA» while the engine starts or a Model downloads.
	Server::get(LocalAi::class)->startingLists();
	if ($settings->inMaintenance()) {
		Server::get(IJobList::class)->add(SetUpIa::class);
	} else {
		Server::get(LocalAi::class)->setUp($settings);
	}
	return false;
};
