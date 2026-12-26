<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\SetupChecks;

use OCP\App\IAppManager;
use OCP\SetupCheck\ISetupCheck;
use OCP\SetupCheck\SetupResult;

/**
 * The antivirus off or without an answer, on Nextcloud's «Vista general» of the administration settings. AIO's start
 * turns the antivirus app off when ClamAV does not start. AIO's switch for ClamAV says whether the server should have it.
 */
class Antivirus implements ISetupCheck {
	/** What to do about a container that is missing or does not answer. */
	public const REMEDY = ' En la página de AIO, detén los contenedores y vuelve a iniciarlos: la suite queda sin servicio unos minutos. Si el aviso sigue, contacta a APS Conecta.';

	public function __construct(
		private IAppManager $apps,
	) {
	}

	public function getCategory(): string {
		return 'system';
	}

	public function getName(): string {
		return 'Antivirus';
	}

	public function run(): SetupResult {
		if (getenv('CLAMAV_ENABLED') !== 'yes') {
			return SetupResult::success();
		}
		if (!$this->apps->isEnabledForAnyone('files_antivirus')) {
			return SetupResult::warning('El antivirus está apagado: los archivos que el personal sube no se revisan en busca de virus.' . self::REMEDY);
		}
		if (!$this->answers()) {
			return SetupResult::warning('El antivirus no responde: los archivos no se revisan en busca de virus, y la suite puede rechazar los que el personal sube.' . self::REMEDY);
		}
		return SetupResult::success();
	}

	/** Whether ClamAV answers the PING of AIO's own health check, within 2 s to connect and 2 s to answer. */
	private function answers(): bool {
		$clamav = @fsockopen((string)getenv('CLAMAV_HOST'), 3310, timeout: 2);
		if ($clamav === false) {
			return false;
		}
		stream_set_timeout($clamav, 2);
		fwrite($clamav, "PING\n");
		return fgets($clamav) === "PONG\n";
	}
}
