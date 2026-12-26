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
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\IAppConfig;
use OCP\IConfig;
use OCP\IDateTimeFormatter;
use OCP\IRequest;

/** The ventana nocturna, for an administrator alone: AIO holds its start in UTC, and the place shows it in the centre's time. */
class NightWindowController extends OCSController {
	public function __construct(
		IRequest $request,
		private Aio $aio,
		private History $history,
		private IAppConfig $appConfig,
		private IConfig $config,
		private IDateTimeFormatter $dates,
		private ITimeFactory $time,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/night-window')]
	public function nightWindow(): DataResponse {
		try {
			return new DataResponse($this->window($this->aio->settings()['daily_backup_time']));
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo leer la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
	}

	/** @param string $start HH:MM on the centre's clock */
	#[ApiRoute(verb: 'PUT', url: '/api/v1/night-window')]
	public function moveNightWindow(string $start): DataResponse {
		if (!preg_match('/^([01]\d|2[0-3]):[0-5]\d$/D', $start)) {
			return new DataResponse(['message' => 'La hora debe ser como 02:00.'], Http::STATUS_BAD_REQUEST);
		}
		$time = $this->shifted($start, -$this->offset());
		try {
			$held = $this->aio->settings()['daily_backup_time'];
			if ($held !== $time) {
				$this->aio->change('daily_backup_time', $time);
			}
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo cambiar la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
		// The «IA» contract holds the time AIO holds (aps/provisionador/steps/local_ai.py), also while «IA» is off.
		if ($this->appConfig->hasKey('ia', 'installed_version')) {
			$this->appConfig->setValueString('ia', 'backup_time', $time);
		}
		if ($held !== $time) {
			$this->history->add("Movió la ventana nocturna de las {$this->shifted($held, $this->offset())} a las $start.");
		}
		return new DataResponse($this->window($time));
	}

	/**
	 * The window's start on the centre's clock, null without a daily backup, and the clock's next change within a year,
	 * null without one: its date and the start from then on, for AIO's time stays.
	 *
	 * @return array{start: ?string, clock_change: ?array{date: string, start: string}}
	 */
	private function window(string $time): array {
		if ($time === '') {
			return ['start' => null, 'clock_change' => null];
		}
		$zone = $this->zone();
		$now = $this->time->getTime();
		foreach ($zone->getTransitions($now, $now + 366 * 86400) as $transition) {
			if ($transition['offset'] !== $this->offset()) {
				$change = [
					'date' => $this->dates->formatDate($transition['ts'], 'long', $zone),
					'start' => $this->shifted($time, $transition['offset']),
				];
				break;
			}
		}
		return ['start' => $this->shifted($time, $this->offset()), 'clock_change' => $change ?? null];
	}

	private function zone(): \DateTimeZone {
		return new \DateTimeZone($this->config->getSystemValueString('default_timezone', 'UTC'));
	}

	/** The seconds the centre's clock is ahead of UTC now. */
	private function offset(): int {
		return $this->zone()->getOffset($this->time->getDateTime());
	}

	/** An HH:MM, $seconds later on the day's clock. */
	private function shifted(string $time, int $seconds): string {
		return gmdate('H:i', strtotime("1970-01-02 $time UTC") + $seconds);
	}
}
