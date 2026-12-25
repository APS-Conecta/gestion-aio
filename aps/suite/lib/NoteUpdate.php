<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\App\IAppManager;
use OCP\IAppConfig;
use OCP\Migration\IOutput;
use OCP\Migration\IRepairStep;

/** Each update of the suite, in the place's history. The Suite app carries the Suite release's version. */
class NoteUpdate implements IRepairStep {
	public function __construct(
		private IAppConfig $appConfig,
		private IAppManager $apps,
		private History $history,
	) {
	}

	public function getName(): string {
		return 'Historial de la suite';
	}

	public function run(IOutput $output): void {
		// Nextcloud sets it once the repair steps ran; `occ maintenance:repair` runs them too, with no update.
		$before = $this->appConfig->getValueString('aps_suite', 'installed_version');
		$now = $this->apps->getAppVersion('aps_suite', false);
		if ($before !== $now) {
			$this->history->add("La suite se actualizó de la versión $before a la versión $now.");
		}
	}
}
