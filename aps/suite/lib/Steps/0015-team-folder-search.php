<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\BackgroundJob\IndexTeamFolders;
use OCA\ApsSuite\Migration\Settings;
use OCP\BackgroundJob\IJobList;
use OCP\IAppConfig;
use OCP\Server;

// Full-text search holds the documents of the team folders, which its files provider leaves out as it ships, and a job
// indexes them once the suite is up. It runs once and sets the option even where it is saved as off, since the
// provider's settings page saves every option with the one changed; an administrator who turns it off later keeps it so.
return static function (Settings $settings): void {
	Server::get(IAppConfig::class)->setValueBool('files_fulltextsearch', 'files_group_folders', true);
	Server::get(IJobList::class)->add(IndexTeamFolders::class);
};
