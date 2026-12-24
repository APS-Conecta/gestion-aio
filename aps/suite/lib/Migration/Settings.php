<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OC\Installer;
use OCP\App\IAppManager;
use OCP\IAppConfig;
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
		private IAppManager $appManager,
		private Installer $installer,
	) {
	}

	/** An answer the install handed to the Suite app, or $default. */
	public function answer(string $key, string $default): string {
		return $this->appConfig->getValueString('aps_suite', $key, $default);
	}

	public function system(string $key, mixed $value): void {
		$set = json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
		if (isset($set[$key]) && $set[$key] !== $this->config->getSystemValue($key)) {
			return;
		}
		$this->config->setSystemValue($key, $value);
		$set[$key] = $value;
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode($set));
	}

	public function enableApp(string $app): void {
		// What `occ app:enable` does: a shipped app that was never enabled has no installed version until installApp.
		$this->installer->installApp($app);
		$this->appManager->enableApp($app);
	}
}
