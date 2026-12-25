<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\SetupChecks;

use OCA\ApsSuite\BackgroundJob\UpdateStoreApps;
use OCA\ApsSuite\Migration\Steps;
use OCP\IAppConfig;
use OCP\SetupCheck\ISetupCheck;
use OCP\SetupCheck\SetupResult;

/** The steps that failed on their last run and the store apps that failed to update last night, on Nextcloud's «Vista general» of the administration settings. */
class FailedSteps implements ISetupCheck {
	public function __construct(
		private IAppConfig $appConfig,
	) {
	}

	public function getCategory(): string {
		return 'system';
	}

	public function getName(): string {
		return 'Pasos de la suite';
	}

	public function run(): SetupResult {
		$failed = [
			...$this->appConfig->getValueArray('aps_suite', Steps::FAILED),
			...$this->appConfig->getValueArray('aps_suite', UpdateStoreApps::FAILED),
		];
		if ($failed === []) {
			return SetupResult::success();
		}
		return SetupResult::error(implode(' ', $failed) . ' La suite vuelve a intentarlo en su próxima actualización. Si el aviso sigue, contacta a APS Conecta.');
	}
}
