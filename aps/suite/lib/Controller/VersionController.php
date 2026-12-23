<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCP\App\IAppManager;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\IRequest;

/** The Suite release «Administración de la suite» runs in, for an administrator alone: no staff attribute is set. */
class VersionController extends OCSController {
	public function __construct(
		IRequest $request,
		private IAppManager $appManager,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/version')]
	public function version(): DataResponse {
		return new DataResponse(['version' => $this->appManager->getAppVersion('aps_suite')]);
	}
}
