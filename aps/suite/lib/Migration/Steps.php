<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OCP\IAppConfig;
use OCP\Migration\IOutput;
use OCP\Migration\IRepairStep;
use Psr\Log\LoggerInterface;

/**
 * Runs the pending steps of lib/Steps in file-name order: each file returns a function of Settings. The ids of the
 * steps run are kept, so a first install runs every step and a server behind runs those it has not run. A step that
 * answers false stays pending and the later steps go on: it is not ready (its app or its answer is not there yet), or
 * it must run every time, as the groups step and those of the Safety list do. So does a step that throws, which is also
 * logged and kept in FAILED, one sentence each, until the next run. When it is a command that failed, FAILED alone also
 * holds what the command said.
 */
class Steps implements IRepairStep {
	public const FAILED = 'failed';
	private const SAID = ' El comando dijo: ';
	/** Steps of the Safety list that a server may keep as run, from a build where they ran once. */
	private const RAN_ONCE = ['0005-antivirus', '0008-security'];

	public function __construct(
		private IAppConfig $appConfig,
		private Settings $settings,
		private LoggerInterface $logger,
	) {
	}

	public function getName(): string {
		return 'Pasos de la suite';
	}

	public function run(IOutput $output): void {
		foreach ($this->pending() as $failure) {
			$output->warning($failure);
		}
	}

	/**
	 * Runs the pending steps and returns a sentence for each one that failed, without what its command said, for
	 * Nextcloud's upgrade logs them. Nothing a step throws gets out: Nextcloud's upgrade survives an \Exception of a
	 * repair step, but an \Error leaves the server in maintenance mode.
	 *
	 * @return list<string>
	 */
	public function pending(): array {
		$this->appConfig->setValueArray('aps_suite', self::FAILED, []);
		$this->appConfig->deleteKey('aps_suite', Settings::ENFORCED);
		$files = glob(__DIR__ . '/../Steps/*.php');
		sort($files);
		foreach ($files as $file) {
			$this->runStep(basename($file, '.php'));
		}
		return array_map(
			static fn (string $failure): string => explode(self::SAID, $failure, 2)[0],
			$this->appConfig->getValueArray('aps_suite', self::FAILED),
		);
	}

	/** Runs one step unless it is done, and keeps that it is or its failure, beside the others'. */
	public function runStep(string $id): void {
		$done = json_decode($this->appConfig->getValueString('aps_suite', 'steps', '[]'), true);
		$done = array_values(array_diff($done, self::RAN_ONCE));
		if (in_array($id, $done, true)) {
			return;
		}
		try {
			if ((require __DIR__ . "/../Steps/$id.php")($this->settings) !== false) {
				$this->appConfig->setValueString('aps_suite', 'steps', json_encode([...$done, $id]));
			}
		} catch (\Throwable $error) {
			$failure = "El paso «{$id}» falló: " . rtrim($error->getMessage() ?: $error::class, '.') . '.';
			$said = $error instanceof CommandFailed && $error->said !== '' ? self::SAID . rtrim($error->said, '.') . '.' : '';
			$this->appConfig->setValueArray('aps_suite', self::FAILED, [...$this->appConfig->getValueArray('aps_suite', self::FAILED), $failure . $said]);
			$this->logger->error($failure, ['app' => 'aps_suite', 'exception' => $error]);
		}
	}
}
