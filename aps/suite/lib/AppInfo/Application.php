<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\AppInfo;

use OCA\ApsSuite\Door;
use OCA\ApsSuite\SetupChecks\Address;
use OCA\ApsSuite\SetupChecks\Antivirus;
use OCA\ApsSuite\SetupChecks\FailedSteps;
use OCA\ApsSuite\SetupChecks\Search;
use OCP\AppFramework\App;
use OCP\AppFramework\Bootstrap\IBootContext;
use OCP\AppFramework\Bootstrap\IBootstrap;
use OCP\AppFramework\Bootstrap\IRegistrationContext;

class Application extends App implements IBootstrap {
	public function __construct() {
		parent::__construct('aps_suite');
	}

	public function register(IRegistrationContext $context): void {
		$context->registerSetupCheck(FailedSteps::class);
		$context->registerSetupCheck(Antivirus::class);
		$context->registerSetupCheck(Search::class);
		$context->registerSetupCheck(Address::class);
	}

	public function boot(IBootContext $context): void {
		if (!\OC::$CLI) {
			$context->injectFn(static fn (Door $door) => $door->guard());
		}
	}
}
