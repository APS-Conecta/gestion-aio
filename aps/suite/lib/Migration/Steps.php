<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OCP\IAppConfig;
use OCP\Migration\IOutput;
use OCP\Migration\IRepairStep;

/**
 * Runs the pending steps of lib/Steps in file-name order: each file returns a function of Settings. The ids of the
 * steps run are kept, so a first install runs every step and a server behind runs those it has not run. A step that
 * answers false stays pending and the later steps go on: it is not ready (its app or its answer is not there yet), or
 * it must run every time, as the groups step does.
 */
class Steps implements IRepairStep {
	public function __construct(
		private IAppConfig $appConfig,
		private Settings $settings,
	) {
	}

	public function getName(): string {
		return 'Pasos de la suite';
	}

	public function run(IOutput $output): void {
		$this->pending();
	}

	public function pending(): void {
		$done = json_decode($this->appConfig->getValueString('aps_suite', 'steps', '[]'), true);
		$files = glob(__DIR__ . '/../Steps/*.php');
		sort($files);
		foreach ($files as $file) {
			$id = basename($file, '.php');
			if (in_array($id, $done, true)) {
				continue;
			}
			if ((require $file)($this->settings) === false) {
				continue;
			}
			$done[] = $id;
			$this->appConfig->setValueString('aps_suite', 'steps', json_encode($done));
		}
	}
}
