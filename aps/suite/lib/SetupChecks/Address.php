<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\SetupChecks;

use OCA\ApsSuite\Aio;
use OCP\SetupCheck\ISetupCheck;
use OCP\SetupCheck\SetupResult;

/**
 * The address container missing or its last publish failed, on Nextcloud's «Vista general» of the administration settings.
 * AIO says it, and says no fault of a server without a claim.
 */
class Address implements ISetupCheck {
	private const MEANS = ' Si la dirección del servidor en la red cambia, el personal no puede abrir la suite por su nombre.';

	public function __construct(
		private Aio $aio,
	) {
	}

	public function getCategory(): string {
		return 'system';
	}

	public function getName(): string {
		return 'Dirección de la suite';
	}

	public function run(): SetupResult {
		try {
			$fault = $this->aio->updates()['address_fault'] ?? null; // updates() hands over AIO's whole answer
		} catch (\Throwable) {
			return SetupResult::info('AIO no responde: no se sabe si la suite publica la dirección del servidor en la red.');
		}
		return match ($fault) {
			'missing' => SetupResult::warning('La suite no está publicando su dirección en la red.' . self::MEANS . Antivirus::REMEDY),
			'not published' => SetupResult::warning('La suite no pudo publicar su dirección en la red.' . self::MEANS . ' Revisa que el servidor tenga internet: la suite vuelve a intentarlo cada 10 minutos. Si el aviso sigue, contacta a APS Conecta.'),
			default => SetupResult::success(),
		};
	}
}
