<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;
use OCA\GroupFolders\Command\Group;
use OCA\GroupFolders\Folder\FolderManager;
use OCP\IAppConfig;
use OCP\IDBConnection;
use OCP\Server;

// The team folders of ../folders.json, which the Provisionador reads too: the fixed ones, the one of each team the
// install hands over and that of each Optional app it hands over, once it hands a Centro over. The step always answers
// false, so every run makes the folders that are missing. It gives a folder its groups only as it makes it: from then on
// they are the administrators' and the apps'. `folders_to_grant` holds the folders made whose groups are still to come,
// so the run after a cut one gives them, unless somebody gave the folder a group meanwhile.
return static function (Settings $settings): bool {
	if ($settings->answer('centre_type', '') === '' || !$settings->appEnabled('groupfolders')) {
		return false;
	}
	$declared = json_decode((string)file_get_contents(__DIR__ . '/../folders.json'), true, 512, JSON_THROW_ON_ERROR);
	$wanted = $declared['fixed'];
	foreach (json_decode($settings->answer('teams', '[]'), true) as $team) {
		$wanted[$team['folder']] = $declared['team'];
	}
	foreach (array_intersect_key($declared['apps'], json_decode($settings->answer('apps', '{}'), true)) as [$mount, $groups]) {
		$wanted[$mount] = $groups;
	}

	$folders = Server::get(FolderManager::class);
	$config = Server::get(IAppConfig::class);
	$connection = Server::get(IDBConnection::class);
	$held = [];
	foreach ($folders->getAllFolders() as $folder) {
		$held[$folder->mountPoint] = $folder;
	}
	$toGrant = $config->getValueArray('aps_suite', 'folders_to_grant');
	foreach ($wanted as $mount => $groups) {
		if (!isset($held[$mount])) {
			$toGrant = [...array_diff($toGrant, [$mount]), $mount];
			$config->setValueArray('aps_suite', 'folders_to_grant', $toGrant);
			$id = $folders->createFolder($mount);
		} elseif (in_array($mount, $toGrant, true)) {
			$id = $held[$mount]->id;
		} else {
			continue;
		}
		if (($held[$mount]->groups ?? []) === []) {
			// All of them or none: a folder with some would pass for one somebody changed.
			$connection->beginTransaction();
			try {
				foreach ($groups as $group => $words) {
					$folders->addApplicableGroup($id, $group);
					$folders->setGroupPermissions($id, $group, array_sum(array_map(fn (string $word): int => Group::PERMISSION_VALUES[$word], $words)));
				}
				$connection->commit();
			} catch (\Throwable $error) {
				$connection->rollBack();
				throw $error;
			}
		}
		$toGrant = array_values(array_diff($toGrant, [$mount]));
		$config->setValueArray('aps_suite', 'folders_to_grant', $toGrant);
	}
	return false;
};
