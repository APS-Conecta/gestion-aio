<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCA\ApsSuite\Aio;
use OCA\ApsSuite\History;
use OCP\AppFramework\Http;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\IRequest;

/** AIO's backup time, automatic updates and daily backup, and what the place changes of them, for an administrator alone. */
class AioSettingsController extends OCSController {
	public function __construct(
		IRequest $request,
		private Aio $aio,
		private History $history,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/aio-settings')]
	public function aioSettings(): DataResponse {
		try {
			return new DataResponse($this->aio->settings());
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo leer la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
	}

	/** The pause: AIO's own switch for automatic updates, which stays as it is left. */
	#[ApiRoute(verb: 'PUT', url: '/api/v1/automatic-updates')]
	public function automaticUpdates(bool $enabled): DataResponse {
		try {
			$settings = $this->aio->settings();
			if ($settings['automatic_updates'] === $enabled) {
				return new DataResponse($settings);
			}
			$settings = $this->aio->change('automatic_updates', $enabled);
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo cambiar la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
		$this->history->add($enabled ? 'Reanudó las actualizaciones automáticas.' : 'Pausó las actualizaciones automáticas.');
		return new DataResponse($settings);
	}
}
