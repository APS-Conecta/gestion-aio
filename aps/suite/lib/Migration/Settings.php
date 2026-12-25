<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OCP\IAppConfig;
use OCP\IConfig;

/**
 * What a step may read and set. A setting changes only while it still holds the value the suite set before:
 * the suite records each value it sets, so one the administrator changed is kept. On a server where the install set it
 * before its step moved here there is no record: a value other than the step's is the administrator's, and is kept too.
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

	public function system(string $key, string|int $value): void {
		$this->keep($key, $this->config->getSystemValue($key), $value, fn () => $this->config->setSystemValue($key, $value));
	}

	/** An app's setting (Nextcloud's own are the app «core»). */
	public function app(string $app, string $key, string $value): void {
		$this->keep("$app/$key", $this->appConfig->getValueString($app, $key), $value, fn () => $this->appConfig->setValueString($app, $key, $value));
	}

	private function keep(string $id, mixed $current, string|int $value, callable $write): void {
		$set = json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
		if ($current !== ($set[$id] ?? ($current === '' ? '' : $value))) {
			return;
		}
		$write();
		$set[$id] = $value;
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode($set));
	}

	/** An app's setting, always set to $value: the safety list keeps it, so no administrator's value outlives a step. */
	public function enforceApp(string $app, string $key, string $value): void {
		$this->appConfig->setValueString($app, $key, $value);
	}
}
