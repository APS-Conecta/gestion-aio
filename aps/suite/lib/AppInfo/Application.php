<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\AppInfo;

use OCA\ApsSuite\Door;
use OCA\ApsSuite\Listener\EstablishmentName;
use OCA\ApsSuite\Notifier;
use OCA\ApsSuite\SetupChecks\Address;
use OCA\ApsSuite\SetupChecks\Antivirus;
use OCA\ApsSuite\SetupChecks\FailedSteps;
use OCA\ApsSuite\SetupChecks\Search;
use OCA\ApsSuite\TurnedOffApps;
use OCP\App\Events\AppDisableEvent;
use OCP\App\Events\AppEnableEvent;
use OCP\AppFramework\App;
use OCP\AppFramework\Bootstrap\IBootContext;
use OCP\AppFramework\Bootstrap\IBootstrap;
use OCP\AppFramework\Bootstrap\IRegistrationContext;
use OCP\AppFramework\Http\Events\BeforeLoginTemplateRenderedEvent;
use OCP\AppFramework\Http\Events\BeforeTemplateRenderedEvent;

class Application extends App implements IBootstrap {
	public function __construct() {
		parent::__construct('aps_suite');
	}

	public function register(IRegistrationContext $context): void {
		$context->registerNotifierService(Notifier::class);
		$context->registerEventListener(AppDisableEvent::class, TurnedOffApps::class);
		$context->registerEventListener(AppEnableEvent::class, TurnedOffApps::class);
		$context->registerSetupCheck(FailedSteps::class);
		$context->registerSetupCheck(Antivirus::class);
		$context->registerSetupCheck(Search::class);
		$context->registerSetupCheck(Address::class);
		$context->registerEventListener(BeforeTemplateRenderedEvent::class, EstablishmentName::class);
		$context->registerEventListener(BeforeLoginTemplateRenderedEvent::class, EstablishmentName::class);
	}

	public function boot(IBootContext $context): void {
		if (!\OC::$CLI) {
			$context->injectFn(static fn (Door $door) => $door->guard());
		}
	}
}
