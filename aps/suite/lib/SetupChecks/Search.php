<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\SetupChecks;

use OCP\App\IAppManager;
use OCP\Http\Client\IClientService;
use OCP\SetupCheck\ISetupCheck;
use OCP\SetupCheck\SetupResult;

/**
 * Full-text search off or its engine without an answer, on Nextcloud's «Vista general» of the administration settings.
 * AIO's start turns its three apps off when the engine does not start. AIO's switch for it says whether the server should
 * have it.
 */
class Search implements ISetupCheck {
	private const APPS = ['fulltextsearch', 'fulltextsearch_elasticsearch', 'files_fulltextsearch'];

	public function __construct(
		private IAppManager $apps,
		private IClientService $clientService,
	) {
	}

	public function getCategory(): string {
		return 'system';
	}

	public function getName(): string {
		return 'Búsqueda de archivos por su texto';
	}

	public function run(): SetupResult {
		if (getenv('FULLTEXTSEARCH_ENABLED') !== 'yes') {
			return SetupResult::success();
		}
		$fault = match (true) {
			array_filter(self::APPS, $this->apps->isEnabledForAnyone(...)) !== self::APPS => 'está apagada',
			!$this->answers() => 'no responde',
			default => null,
		};
		return $fault === null ? SetupResult::success() : SetupResult::warning("La búsqueda de archivos por su texto $fault: el personal los encuentra por su nombre, pero no por lo que dicen." . Antivirus::REMEDY);
	}

	/** Whether the engine passes AIO's own health check (Containers/fulltextsearch/healthcheck.sh), within 4 s. */
	private function answers(): bool {
		try {
			$answer = $this->clientService->newClient()->get(
				getenv('FULLTEXTSEARCH_PROTOCOL') . '://' . getenv('FULLTEXTSEARCH_HOST') . ':' . getenv('FULLTEXTSEARCH_PORT') . '/_cluster/health?filter_path=status',
				[
					'auth' => [(string)getenv('FULLTEXTSEARCH_USER'), (string)getenv('FULLTEXTSEARCH_PASSWORD')],
					'timeout' => 4,
					'allow_redirects' => false,
					'proxy' => '',
					'nextcloud' => ['allow_local_address' => true],
				],
			);
			return preg_match('/"status":\s*"(green|yellow)"/', (string)$answer->getBody()) === 1;
		} catch (\Throwable) {
			return false;
		}
	}
}
