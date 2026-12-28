<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\BackgroundJob;

use OCA\ApsSuite\LocalAi;
use OCA\ApsSuite\Migration\Steps;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\IJobList;
use OCP\BackgroundJob\TimedJob;

/** Runs the «IA» step once after an update without the wizard, as soon as the engine answers, and leaves. */
class SetUpIa extends TimedJob {
	public function __construct(
		ITimeFactory $time,
		private Steps $steps,
		private LocalAi $ai,
		private IJobList $jobs,
	) {
		parent::__construct($time);
		$this->setInterval(60);
	}

	protected function run($argument): void {
		if ($this->ai->answers()) {
			$this->jobs->remove(self::class);
			$this->steps->pending('0021-ia');
		}
	}
}
