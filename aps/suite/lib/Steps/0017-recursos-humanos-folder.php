<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;
use OCA\GroupFolders\Folder\FolderManager;
use OCP\Constants;
use OCP\Server;

// The Secretario/a de Dirección loses the folder of «Recursos Humanos», which the install gave them up to v1.4.0. It
// runs once, so a grant an administrator gives back later stays, and takes only the install's own grant, of every
// permission: the app gives an Overview group read-only.
return static function (Settings $settings): bool {
	if (!$settings->appEnabled('groupfolders')) {
		return false;
	}
	$folders = Server::get(FolderManager::class);
	foreach ($folders->getAllFolders() as $folder) {
		if ($folder->mountPoint === 'Unidades/Recursos Humanos'
			&& ($folder->groups['role-secretario-direccion']['permissions'] ?? 0) === Constants::PERMISSION_ALL) {
			$folders->removeApplicableGroup($folder->id, 'role-secretario-direccion');
		}
	}
	return true;
};
