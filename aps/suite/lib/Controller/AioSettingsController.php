<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCP\AppFramework\Http;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\Http\Client\IClientService;
use OCP\IRequest;

/** AIO's backup time, automatic updates and daily backup, read through AIO's token, for an administrator alone. */
class AioSettingsController extends OCSController {
	private const KEYS = ['daily_backup_time', 'automatic_updates', 'daily_backup'];

	public function __construct(
		IRequest $request,
		private IClientService $clientService,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/aio-settings')]
	public function aioSettings(): DataResponse {
		try {
			// AIO answers this route in plain HTTP on its private Docker network alone. The token goes in a header, which AIO's access log does not hold, and is never logged here.
			// Nextcloud's client refuses an address of that network by default: this request alone may reach it, and goes nowhere else, by a redirect or the server's proxy.
			$answer = $this->clientService->newClient()->get(
				(getenv('APS_AIO_API') ?: 'http://nextcloud-aio-mastercontainer:8081') . '/api/aps/settings',
				[
					'headers' => ['X-APS-Token' => (string)getenv('AIO_TOKEN')],
					'timeout' => 10,
					'allow_redirects' => false,
					'proxy' => '',
					'nextcloud' => ['allow_local_address' => true],
				],
			);
			$settings = array_intersect_key(json_decode((string)$answer->getBody(), true, 8, JSON_THROW_ON_ERROR), array_flip(self::KEYS));
			if (count($settings) !== count(self::KEYS)) {
				throw new \UnexpectedValueException();
			}
			return new DataResponse($settings);
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo leer la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
	}
}
