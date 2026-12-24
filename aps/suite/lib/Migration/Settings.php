<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OCP\IAppConfig;
use OCP\ICertificateManager;
use OCP\IConfig;

/**
 * What a step may read and set. A system setting changes only while it still holds the value the suite set before:
 * the suite records each value it sets, so one the administrator changed is kept.
 */
class Settings {
	private const SET = 'set';

	public function __construct(
		private IConfig $config,
		private IAppConfig $appConfig,
		private ICertificateManager $certificates,
	) {
	}

	/** An answer the install handed to the Suite app, or $default. */
	public function answer(string $key, string $default): string {
		return $this->appConfig->getValueString('aps_suite', $key, $default);
	}

	public function system(string $key, string $value): void {
		$set = json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
		if (isset($set[$key]) && $set[$key] !== $this->config->getSystemValue($key)) {
			return;
		}
		$this->config->setSystemValue($key, $value);
		$set[$key] = $value;
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode($set));
	}

	/** Nextcloud trusts the issuer certificate $pem as $name, unless it already trusts a certificate of that name. */
	public function trustCertificate(string $name, string $pem): void {
		foreach ($this->certificates->listCertificates() as $certificate) {
			if ($certificate->getName() === $name) {
				return;
			}
		}
		$this->certificates->addCertificate($pem, $name);
	}
}
