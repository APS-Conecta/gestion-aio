<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\Http\Client\IClientService;

/** AIO's settings and the changes it takes from the place (php/src/Controller/ApsSuiteController.php), through its token. */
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
		return $this->known($this->ask('GET'));
	}

	/**
	 * Makes one of the changes AIO takes and answers the settings after it.
	 *
	 * @throws \Throwable when AIO refuses it or does not answer
	 */
	public function change(string $name, bool|string $value): array {
		return $this->known($this->ask('POST', ['json' => [$name => $value]]));
	}

	/**
	 * What the server noted about its updates, in seconds since 1970: each time it went back to the release before
	 * ('went_back': 'at', 'from' and 'to'), each night whose update waited because the backup failed ('held_back'), and
	 * since when an update has not ended ('unfinished_update').
	 *
	 * @throws \Throwable when AIO does not answer it
	 */
	public function updates(): array {
		return $this->ask('GET');
	}

	/**
	 * AIO's Components: each with whether it is 'on', whether it will be after the next night ('chosen') and why this
	 * server cannot turn it on, in Spanish ('refused'), null when it can. `change` keeps a choice, by the Component's name.
	 *
	 * @throws \Throwable when AIO does not answer them
	 */
	public function components(): array {
		return $this->ask('GET')['components'] ?? throw new \UnexpectedValueException();
	}

	private function known(array $answer): array {
		$settings = array_intersect_key($answer, array_flip(self::SETTINGS));
		if (count($settings) !== count(self::SETTINGS)) {
			throw new \UnexpectedValueException();
		}
		return $settings;
	}

	private function ask(string $method, array $body = []): array {
		// AIO answers this route in plain HTTP on its private Docker network alone. The token goes in a header, which AIO's access log does not hold, and is never logged here.
		// Nextcloud's client refuses an address of that network by default: this request alone may reach it, and goes nowhere else, by a redirect or the server's proxy.
		$answer = $this->clientService->newClient()->request(
			$method,
			(getenv('APS_AIO_API') ?: 'http://nextcloud-aio-mastercontainer:8081') . '/api/aps/settings',
			$body + [
				'headers' => ['X-APS-Token' => (string)getenv('AIO_TOKEN')],
				'timeout' => 10,
				'allow_redirects' => false,
				'proxy' => '',
				'nextcloud' => ['allow_local_address' => true],
			],
		);
		return json_decode((string)$answer->getBody(), true, 8, JSON_THROW_ON_ERROR);
	}
}
