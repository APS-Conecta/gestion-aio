<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCA\ApsSuite\Aio;
use OCA\ApsSuite\History;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\IConfig;
use OCP\IDateTimeFormatter;
use OCP\IRequest;
use OCP\IUserManager;

/** The place's history with what the server noted about its updates, in the server's time, for an administrator alone. */
class HistoryController extends OCSController {
	public function __construct(
		IRequest $request,
		private Aio $aio,
		private History $history,
		private IConfig $config,
		private IDateTimeFormatter $dates,
		private IUserManager $users,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/history')]
	public function history(): DataResponse {
		$lines = [...$this->history->lines(), ...$this->serverLines()];
		usort($lines, static fn (array $a, array $b): int => $b['at'] <=> $a['at']);
		$zone = new \DateTimeZone($this->config->getSystemValueString('default_timezone', 'UTC'));
		return new DataResponse(array_map(fn (array $line): array => [
			'when' => $this->dates->formatDateTime($line['at'], 'long', 'short', $zone),
			'who' => $line['who'] === null ? 'El servidor' : $this->users->getDisplayName($line['who']) ?? $line['who'],
			'what' => $line['what'],
		], $lines));
	}

	/** What AIO tells of the updates; nothing while it does not answer, which the place's switch shows. */
	private function serverLines(): array {
		try {
			$updates = $this->aio->updates();
		} catch (\Throwable) {
			return [];
		}
		$lines = array_map(static fn (array $back): array => [
			'at' => $back['at'],
			'who' => null,
			'what' => 'Falló la actualización a la versión ' . ltrim($back['from'], 'v') . ': el servidor volvió a la versión ' . ltrim($back['to'], 'v') . '.',
		], $updates['went_back'] ?? []);
		foreach ($updates['held_back'] ?? [] as $at) {
			$lines[] = ['at' => $at, 'who' => null, 'what' => 'La actualización de esa noche quedó retenida porque falló la copia de seguridad.'];
		}
		if (isset($updates['unfinished_update'])) {
			$lines[] = ['at' => $updates['unfinished_update'], 'who' => null, 'what' => 'La actualización de esa noche todavía no termina.'];
		}
		return $lines;
	}
}
