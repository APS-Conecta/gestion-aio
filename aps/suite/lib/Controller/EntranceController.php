<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCA\ApsSuite\Aio;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\Config\IUserConfig;
use OCP\IConfig;
use OCP\IDateTimeFormatter;
use OCP\IRequest;

/** What the place says of the Entrance, for an administrator alone: nothing on a server where there is nothing to say. */
class EntranceController extends OCSController {
	public function __construct(
		IRequest $request,
		private Aio $aio,
		private IConfig $config,
		private IDateTimeFormatter $dates,
		private IUserConfig $userConfig,
		private ?string $userId,
	) {
		parent::__construct('aps_suite', $request);
	}

	/** Who shares the server's ports, and the last failure this administrator has not been told of: asking is the visit. */
	#[ApiRoute(verb: 'GET', url: '/api/v1/entrance')]
	public function entrance(): DataResponse {
		try {
			$entrance = $this->aio->entrance();
		} catch (\Throwable) { // the place's switch shows that AIO does not answer
			$entrance = [];
		}
		$stopped = $entrance['stopped'] ?? null;
		if ($stopped !== null) {
			if ($stopped['at'] > $this->userConfig->getValueInt($this->userId, 'aps_suite', 'entrance_stopped')) {
				$this->userConfig->setValueInt($this->userId, 'aps_suite', 'entrance_stopped', $stopped['at']);
			} else {
				$stopped = null;
			}
		}
		return new DataResponse([
			'shares' => $entrance['shares'] ?? null,
			'stopped' => $stopped === null ? null : $this->told($stopped['at'], $stopped['seconds']),
		]);
	}

	private function told(int $at, int $seconds): string {
		$zone = new \DateTimeZone($this->config->getSystemValueString('default_timezone', 'UTC'));
		$time = $this->dates->formatTime($at, 'short', $zone);
		[$length, $one, $more] = match (true) {
			$seconds < 60 => [1, 'al segundo', 'a los %d segundos'],
			$seconds < 3600 => [60, 'al minuto', 'a los %d minutos'],
			$seconds < 86400 => [3600, 'a la hora', 'a las %d horas'],
			default => [86400, 'al día', 'a los %d días'],
		};
		$count = intdiv($seconds, $length);
		return 'La puerta de entrada de la suite dejó de funcionar el ' . $this->dates->formatDate($at, 'long', $zone)
			. (str_starts_with($time, '1:') ? ' a la ' : ' a las ') . $time
			. ' y volvió ' . ($count === 1 ? $one : sprintf($more, $count)) . '.';
	}
}
