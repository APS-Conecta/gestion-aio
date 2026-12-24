<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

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
	) {
	}

	/** An answer the install handed to the Suite app, or $default. */
	public function answer(string $key, string $default): string {
		return $this->appConfig->getValueString('aps_suite', $key, $default);
	}

	public function system(string $key, string $value): void {
		$this->keeping($key, $this->config->getSystemValue($key), fn () => $this->config->setSystemValue($key, $value), $value);
	}

	/** An app's setting, kept the same way. */
	public function app(string $app, string $key, string $value): void {
		$this->keeping("$app/$key", $this->appConfig->getValueString($app, $key), fn () => $this->appConfig->setValueString($app, $key, $value), $value);
	}

	private function keeping(string $name, mixed $current, callable $write, string $value): void {
		$set = json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
		if (isset($set[$name]) && $set[$name] !== $current) {
			return;
		}
		$write();
		$set[$name] = $value;
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode($set));
	}
}
