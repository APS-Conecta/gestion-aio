<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OCP\IAppConfig;
use OCP\IConfig;

/**
 * What a step may read and set. A system or app setting changes only while it still holds the value the suite set before:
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
		$this->keep($key, $value, fn () => $this->config->getSystemValue($key), fn () => $this->config->setSystemValue($key, $value));
	}

	/** An app's setting, kept the same way as a system setting. */
	public function app(string $app, string $key, string $value): void {
		$this->keep("$app.$key", $value, fn () => $this->appConfig->getValueString($app, $key), fn () => $this->appConfig->setValueString($app, $key, $value));
	}

	private function keep(string $name, string $value, callable $held, callable $set): void {
		$record = json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
		if (isset($record[$name]) && $record[$name] !== $held()) {
			return;
		}
		$set();
		$record[$name] = $value;
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode($record));
	}
}
