<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The apps the install hands over in its answer `apps`, their names by id: each one that is off is enabled, a store app
// after its download and an own or fork app from the code the image carries. It comes first, since later steps and the
// Provisionador's set these apps up, and runs every time `occ aps_suite:steps` does, so an app chosen later comes too;
// `occ upgrade` runs it at every start, in maintenance mode, where an app an administrator turned off stays off. An app
// that fails holds back no other.
return static function (Settings $settings): bool {
	if (\OCP\Server::get(\OCP\IConfig::class)->getSystemValueBool('maintenance')) {
		return false;
	}
	$failed = [];
	foreach (json_decode($settings->answer('apps', '{}'), true) as $app => $name) {
		try {
			if (!$settings->appEnabled($app)) {
				$settings->enableApp($app);
			}
		} catch (\Throwable $error) {
			$failed[] = "«{$name}»";
		}
	}
	if ($failed !== []) {
		throw new \RuntimeException('Nextcloud no pudo instalar ' . implode(', ', $failed), 0, $error);
	}
	return false;
};
