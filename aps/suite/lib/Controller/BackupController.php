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
use OCP\IConfig;
use OCP\IDateTimeFormatter;
use OCP\IRequest;

/** Where AIO's backup goes and how the last one ended, for an administrator alone. AIO holds it and tests a new one. */
class BackupController extends OCSController {
	public function __construct(
		IRequest $request,
		private Aio $aio,
		private History $history,
		private IConfig $config,
		private IDateTimeFormatter $dates,
	) {
		parent::__construct('aps_suite', $request);
	}

	/** The destination, empty when none is set, whether the last backup failed, and when the last good one was made. */
	#[ApiRoute(verb: 'GET', url: '/api/v1/backup')]
	public function backup(): DataResponse {
		try {
			$backup = $this->aio->backup();
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo leer la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
		$zone = new \DateTimeZone($this->config->getSystemValueString('default_timezone', 'UTC'));
		$last = $backup['last_backup'];
		return new DataResponse([
			'destination' => $backup['backup_destination'],
			'failed' => $last['failed'],
			'last' => $last['at'] === null ? null : $this->dates->formatDateTime($last['at'], 'long', 'short', $zone),
		]);
	}

	/** The places on this server that may take the backup, as AIO's route lists them. */
	#[ApiRoute(verb: 'GET', url: '/api/v1/backup-places')]
	public function places(): DataResponse {
		try {
			return new DataResponse($this->aio->backupPlaces());
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudieron leer los discos de este servidor.'], Http::STATUS_BAD_GATEWAY);
		}
	}

	/**
	 * Sends the backup to one of the places, or to another computer; the old copies stay.
	 *
	 * @param ?string $folder the place's folder
	 * @param ?array $ssh the other computer's 'host', 'port', 'user' and 'folder'
	 */
	#[ApiRoute(verb: 'PUT', url: '/api/v1/backup-destination')]
	public function moveBackup(?string $folder = null, ?array $ssh = null): DataResponse {
		if (($folder === null) === ($ssh === null)) {
			return new DataResponse(['message' => 'Elige un destino para las copias de seguridad.'], Http::STATUS_BAD_REQUEST);
		}
		try {
			$held = $this->aio->backup()['backup_destination'];
			$answer = $this->aio->moveBackup($ssh === null ? ['folder' => $folder] : ['ssh' => $ssh]);
			if (isset($answer['refused'])) {
				return new DataResponse(['message' => $answer['refused'], 'key' => $answer['key'] ?? null], Http::STATUS_BAD_REQUEST);
			}
			$destination = $answer['destination'];
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo cambiar la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
		if ($destination !== $held) {
			$this->history->add("Cambió el destino de las copias de seguridad a $destination." . ($held === '' ? '' : " Las copias anteriores siguen en $held."));
		}
		return $this->backup();
	}
}
