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

/** The steps that failed on their last run and what the last night's job of the store apps left undone (an app that did not update, a store or AIO's settings that did not answer, a new Default app that did not install), on Nextcloud's «Vista general» of the administration settings. */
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
		$text = '';
		foreach ([Steps::FAILED => 'en su próxima actualización', UpdateStoreApps::FAILED => 'la próxima noche'] as $key => $again) {
			$failed = $this->appConfig->getValueArray('aps_suite', $key);
			if ($failed !== []) {
				// «Vista general» shows the text as HTML, and what a command said may hold a name that a person chose.
				$text .= htmlspecialchars(implode(' ', $failed), ENT_NOQUOTES) . " La suite vuelve a intentarlo $again. ";
			}
		}
		return $text === '' ? SetupResult::success() : SetupResult::error($text . 'Si el aviso sigue, contacta a APS Conecta.');
	}
}
