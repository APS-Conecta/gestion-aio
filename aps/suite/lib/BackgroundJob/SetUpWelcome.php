<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\BackgroundJob;

use OCA\ApsSuite\Migration\Steps;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\QueuedJob;

/** Runs the welcome step, and the weekly digest's, which reads its Intranet, once after an update without the wizard. */
class SetUpWelcome extends QueuedJob {
	public function __construct(
		ITimeFactory $time,
		private Steps $steps,
	) {
		parent::__construct($time);
	}

	protected function run($argument): void {
		$this->steps->runStep('0019-welcome');
		$this->steps->runStep('0020-weekly-digest');
	}
}
