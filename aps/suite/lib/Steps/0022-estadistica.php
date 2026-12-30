<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;
use OCA\GroupFolders\Command\Group;
use OCA\GroupFolders\Folder\FolderManager;
use OCA\Settings\Service\AuthorizedGroupService;
use OCP\IGroupManager;
use OCP\Server;

// The jefaturas and the Encargado/a de Estadística (REM) use Estadística's «Configuración», and they and the
// administrators fill «REM»: the grants of ../folders.json, which a server installed earlier lacks. It touches theirs
// alone: another group keeps its delegation and its grant. It runs once, when the app, the groups and the folder with
// its first groups are there, so what an administrator changes later stays.
return static function (Settings $settings): bool {
	$declared = json_decode((string)file_get_contents(__DIR__ . '/../folders.json'), true, 512, JSON_THROW_ON_ERROR);
	[$mount, $grants] = $declared['apps']['estadistica'];
	unset($grants['all-staff']);
	$missing = array_filter(array_keys($grants), fn (string $group): bool => !Server::get(IGroupManager::class)->groupExists($group));
	if ($missing !== [] || !$settings->appEnabled('estadistica') || !$settings->appEnabled('groupfolders')) {
		return false;
	}
	$folders = Server::get(FolderManager::class);
	$folder = array_column($folders->getAllFolders(), null, 'mountPoint')[$mount] ?? null;
	if (($folder->groups ?? []) === []) {
		return false;
	}
	$administration = 'OCA\Estadistica\Settings\AdminSettings';
	$delegations = Server::get(AuthorizedGroupService::class);
	$held = array_map(fn ($delegation): string => $delegation->getGroupId(), $delegations->findExistingGroupsForClass($administration));
	foreach (array_diff(array_keys($grants), $held, ['admin']) as $group) {
		$delegations->create($group, $administration);
	}
	foreach ($grants as $group => $words) {
		if (!isset($folder->groups[$group])) {
			$folders->addApplicableGroup($folder->id, $group);
		}
		$folders->setGroupPermissions($folder->id, $group, array_sum(array_map(fn (string $word): int => Group::PERMISSION_VALUES[$word], $words)));
	}
	return true;
};
