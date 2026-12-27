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
 * logged and kept in FAILED, one sentence each, until the next run.
 */
class Steps implements IRepairStep {
	public const FAILED = 'failed';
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
	 * Runs the pending steps and returns a sentence for each one that failed. Nothing a step throws gets out: Nextcloud's
	 * upgrade survives an \Exception of a repair step, but an \Error leaves the server in maintenance mode.
	 *
	 * @return list<string>
	 */
	public function pending(): array {
		$this->appConfig->setValueArray('aps_suite', self::FAILED, []);
		$this->appConfig->deleteKey('aps_suite', Settings::ENFORCED);
		$done = json_decode($this->appConfig->getValueString('aps_suite', 'steps', '[]'), true);
		$done = array_values(array_diff($done, self::RAN_ONCE));
		$files = glob(__DIR__ . '/../Steps/*.php');
		sort($files);
		foreach ($files as $file) {
			$id = basename($file, '.php');
			if (!in_array($id, $done, true) && $this->runStep($id)) {
				$done[] = $id;
				$this->appConfig->setValueString('aps_suite', 'steps', json_encode($done));
			}
		}
		return $this->appConfig->getValueArray('aps_suite', self::FAILED);
	}

	/** Runs one step and keeps its failure beside the others'; whether it is done, so it need not run again. */
	public function runStep(string $id): bool {
		try {
			return (require __DIR__ . "/../Steps/$id.php")($this->settings) !== false;
		} catch (\Throwable $error) {
			$failure = "El paso «{$id}» falló: " . rtrim($error->getMessage() ?: $error::class, '.') . '.';
			$this->appConfig->setValueArray('aps_suite', self::FAILED, [...$this->appConfig->getValueArray('aps_suite', self::FAILED), $failure]);
			$this->logger->error($failure, ['app' => 'aps_suite', 'exception' => $error]);
			return false;
		}
	}
}
