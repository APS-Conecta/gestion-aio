<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\BackgroundJob\SetUpWelcome;
use OCA\ApsSuite\Intranet;
use OCA\ApsSuite\Migration\Settings;
use OCP\BackgroundJob\IJobList;
use OCP\Server;

// Every login lands on IntraVox («Inicio»), and Nextcloud's Dashboard, a second home with Nextcloud's own widgets and
// voice, goes off, until an administrator chooses otherwise. «Inicio» shows the apps that are on and the days of
// «Efemérides Salud», so the step waits until the install hands over that calendar's link, its last answer. It always
// answers false: every run gives IntraVox the facts as they are and the Intranet its permissions. `occ upgrade` runs
// the steps in maintenance mode, where IntraVox's commands are not there, so a job runs this one once the suite is up.
return static function (Settings $settings): bool {
	if ($settings->answer('efemerides', '') === '' || !$settings->appEnabled('intravox') || !$settings->appEnabled('groupfolders')) {
		return false;
	}
	$jobs = Server::get(IJobList::class);
	if ($settings->inMaintenance()) {
		$jobs->add(SetUpWelcome::class);
		return false;
	}
	$jobs->remove(SetUpWelcome::class);
	$settings->system('defaultapp', 'intravox');
	$settings->turnOffApp('dashboard');
	Server::get(Intranet::class)->setUp();
	return false;
};
