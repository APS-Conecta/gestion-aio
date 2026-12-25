<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The fixed groups, from ../groups.json, which the Provisionador reads too, and the Team groups of the teams the install
// hands over, once it hands a Centro over. The step always answers false, so it stays pending and every run makes the
// groups that are missing: one somebody deleted, a newer release's and those of the teams a later run of the wizard adds.
return static function (Settings $settings): bool {
	$type = $settings->answer('centre_type', '');
	if ($type === '') {
		return false;
	}
	$fixed = json_decode((string)file_get_contents(__DIR__ . '/../groups.json'), true, 512, JSON_THROW_ON_ERROR);
	foreach ($fixed as $id => $group) {
		$settings->group($id, str_replace('{type}', $type, $group['name']));
	}
	foreach (json_decode($settings->answer('teams', '[]'), true) as $team) {
		if (isset($team['group'])) {
			$settings->group($team['group'], $team['name']);
		}
	}
	return false;
};
