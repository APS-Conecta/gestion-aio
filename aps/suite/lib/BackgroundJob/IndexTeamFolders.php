<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\BackgroundJob;

use OCA\ApsSuite\Migration\Settings;
use OCA\GroupFolders\Folder\FolderManager;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\TimedJob;
use OCP\IAppConfig;
use OCP\Server;

/**
 * Runs vanilla's index command, which writes only the documents that are not up to date, when the version of the files
 * provider or the groups of a team folder are not those of the last index that ended well: no event of a file tells
 * vanilla's own index job of either, nor of what changed while the search was off. The search answers while it runs.
 */
class IndexTeamFolders extends TimedJob {
	public function __construct(
		ITimeFactory $time,
		private IAppConfig $appConfig,
		private Settings $settings,
	) {
		parent::__construct($time);
		$this->setInterval(12 * 60); // as vanilla's index job
	}

	protected function run($argument): void {
		if (!$this->settings->appEnabled('fulltextsearch')) {
			$this->appConfig->deleteKey('aps_suite', 'team_folders_indexed');
			return;
		}
		if (!$this->settings->appEnabled('groupfolders')) {
			return;
		}
		$state = ['provider ' . $this->appConfig->getValueString('files_fulltextsearch', 'installed_version')];
		foreach (Server::get(FolderManager::class)->getAllFolders() as $folder) {
			foreach (array_keys($folder->groups) as $group) {
				$state[] = "{$folder->id} $group";
			}
		}
		sort($state);
		$state = md5(json_encode($state));
		if ($state !== $this->appConfig->getValueString('aps_suite', 'team_folders_indexed')) {
			$this->settings->occ('fulltextsearch:index', '--no-readline');
			$this->appConfig->setValueString('aps_suite', 'team_folders_indexed', $state);
		}
	}
}
