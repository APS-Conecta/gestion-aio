<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\Http\Client\IClientService;

/** AIO's settings and the changes it takes from the place (php/src/Controller/ApsSuiteController.php), through its token. */
class Aio {
	private const SETTINGS = ['daily_backup_time', 'automatic_updates', 'daily_backup'];
	private const BACKUP = ['backup_destination', 'last_backup'];
	/** Seconds AIO may take to test a destination: more than its own limit (aps/command/destination.py, TESTING). */
	private const TESTING = 300;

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
		return $this->known($this->ask('GET'), self::SETTINGS);
	}

	/**
	 * Makes one of the changes AIO takes and answers the settings after it.
	 *
	 * @throws \Throwable when AIO refuses it or does not answer
	 */
	public function change(string $name, bool|string $value): array {
		return $this->known($this->ask('POST', ['json' => [$name => $value]]), self::SETTINGS);
	}

	/**
	 * What the server noted about its updates, in seconds since 1970: each time it went back to the release before
	 * ('went_back': 'at', 'from' and 'to'), each night whose update waited because the backup failed ('held_back'), since
	 * when an update has not ended ('unfinished_update'), and the last night: when it 'ended' and what its 'update' left
	 * ('night'). And whether each of the suite's 'containers' runs, null when Docker does not say.
	 *
	 * @throws \Throwable when AIO does not answer it
	 */
	public function updates(): array {
		return $this->ask('GET');
	}

	/**
	 * What there is to hear of the Entrance: the sentence that names who else has the server's ports ('shares'), null when
	 * nobody, and when it last let them go unplanned ('stopped': 'at', in seconds since 1970, and for how many 'seconds').
	 * Empty for an AIO that does not tell it yet.
	 *
	 * @throws \Throwable when AIO does not answer
	 */
	public function entrance(): array {
		return $this->ask('GET')['entrance'] ?? [];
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

	/**
	 * Where the backup goes ('backup_destination', a folder or another computer's address, without a password) and the
	 * last one ('last_backup': 'at', when the last good one was made, in seconds since 1970, and 'failed').
	 *
	 * @throws \Throwable when AIO does not answer it
	 */
	public function backup(): array {
		return $this->known($this->ask('GET'), self::BACKUP);
	}

	/**
	 * The places on the server that may take the backup, each with its 'folder', its 'disk', null for the system's, its
	 * 'free' bytes and the 'reason' why it cannot take it, null when it can.
	 *
	 * @throws \Throwable when AIO does not answer them
	 */
	public function backupPlaces(): array {
		return $this->ask('GET', [], 'backup-destination', 60)['places'] ?? throw new \UnexpectedValueException();
	}

	/**
	 * Has AIO test a destination and send the backup there: 'destination', or 'refused', why not, in Spanish, with AIO's
	 * public 'key' for another computer. AIO's side checks what the person typed.
	 *
	 * @param array $destination one of 'folder', a place's, or 'ssh', with 'host', 'port', 'user' and 'folder'
	 * @throws \Throwable when AIO does not answer
	 */
	public function moveBackup(array $destination): array {
		return $this->ask('POST', ['json' => $destination], 'backup-destination', self::TESTING);
	}

	private function known(array $answer, array $names): array {
		$settings = array_intersect_key($answer, array_flip($names));
		if (count($settings) !== count($names)) {
			throw new \UnexpectedValueException();
		}
		return $settings;
	}

	private function ask(string $method, array $body = [], string $route = 'settings', int $timeout = 10): array {
		// AIO answers these routes in plain HTTP on its private Docker network alone. The token goes in a header, which AIO's access log does not hold, and is never logged here.
		// Nextcloud's client refuses an address of that network by default: this request alone may reach it, and goes nowhere else, by a redirect or the server's proxy.
		$answer = $this->clientService->newClient()->request(
			$method,
			(getenv('APS_AIO_API') ?: 'http://nextcloud-aio-mastercontainer:8081') . "/api/aps/$route",
			$body + [
				'headers' => ['X-APS-Token' => (string)getenv('AIO_TOKEN')],
				'timeout' => $timeout,
				'allow_redirects' => false,
				'proxy' => '',
				'nextcloud' => ['allow_local_address' => true],
			],
		);
		return json_decode((string)$answer->getBody(), true, 8, JSON_THROW_ON_ERROR);
	}
}
