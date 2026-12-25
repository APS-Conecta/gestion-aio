<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\Http\Client\IClientService;

/** AIO's settings, read through its token. */
class Aio {
	private const SETTINGS = ['daily_backup_time', 'automatic_updates', 'daily_backup'];

	public function __construct(
		private IClientService $clientService,
	) {
	}

	/**
	 * AIO's backup time (UTC), its automatic updates and its daily backup.
	 *
	 * @throws \Throwable when AIO does not answer them
	 */
	public function settings(): array {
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
		$settings = array_intersect_key(json_decode((string)$answer->getBody(), true, 8, JSON_THROW_ON_ERROR), array_flip(self::SETTINGS));
		if (count($settings) !== count(self::SETTINGS)) {
			throw new \UnexpectedValueException();
		}
		return $settings;
	}
}
