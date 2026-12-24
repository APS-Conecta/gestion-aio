<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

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
		private IAppManager $apps,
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

	public function appEnabled(string $app): bool {
		return $this->apps->isEnabledForAnyone($app);
	}

	/** Runs an occ command as a separate process, so a command of an app that came after this process started is there. */
	public function occ(string ...$args): void {
		$command = array_map('escapeshellarg', [PHP_BINARY, \OC::$SERVERROOT . '/occ', ...$args]);
		exec(implode(' ', $command) . ' >/dev/null 2>&1', $output, $code);
		if ($code !== 0) {
			throw new \RuntimeException('occ ' . $args[0] . ' failed');
		}
	}
}
