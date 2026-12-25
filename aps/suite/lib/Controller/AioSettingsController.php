<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCA\ApsSuite\Aio;
use OCP\AppFramework\Http;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\IRequest;

/** AIO's backup time, automatic updates and daily backup, read through AIO's token, for an administrator alone. */
class AioSettingsController extends OCSController {
	public function __construct(
		IRequest $request,
		private Aio $aio,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/aio-settings')]
	public function aioSettings(): DataResponse {
		try {
			return new DataResponse($this->aio->settings());
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo leer la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
	}
}
