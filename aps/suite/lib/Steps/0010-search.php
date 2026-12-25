<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Full-text search's first index, built with vanilla's own command as AIO's first start does; vanilla's index job keeps
// it current. The step waits until the engine's app and the files provider are on, and for `occ aps_suite:steps`: `occ
// upgrade` runs it in maintenance mode, where a child occ loads no app commands. A server whose install built the index
// before the step moved here hands that over, and it is not built again.
return static function (Settings $settings): bool {
	if ($settings->answer('search_index', '') === 'built') {
		return true;
	}
	if (!$settings->appEnabled('fulltextsearch') || !$settings->appEnabled('files_fulltextsearch')
		|| \OCP\Server::get(\OCP\IConfig::class)->getSystemValueBool('maintenance')) {
		return false;
	}
	$settings->occ('fulltextsearch:index', '--no-readline');
	return true;
};
