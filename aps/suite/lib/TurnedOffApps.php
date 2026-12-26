<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\App\Events\AppDisableEvent;
use OCP\App\Events\AppEnableEvent;
use OCP\EventDispatcher\Event;
use OCP\EventDispatcher\IEventListener;
use OCP\IAppConfig;
use OCP\IUserSession;

/**
 * The apps an administrator turned off in Nextcloud, until they are on again: the check after the night tells them from
 * an app that an update left off, which nobody signed in to do.
 * shortcut: an app somebody turns off with occ counts as one an update left off; note it here if centres come to do that.
 *
 * @implements IEventListener<AppEnableEvent|AppDisableEvent>
 */
class TurnedOffApps implements IEventListener {
	private const KEY = 'turned_off_apps';

	public function __construct(
		private IAppConfig $appConfig,
		private IUserSession $session,
	) {
	}

	/** @return list<string> their ids */
	public function ids(): array {
		return $this->appConfig->getValueArray('aps_suite', self::KEY);
	}

	/** @param list<string> $ids */
	public function add(array $ids): void {
		$this->appConfig->setValueArray('aps_suite', self::KEY, array_values(array_unique([...$this->ids(), ...$ids])));
	}

	public function handle(Event $event): void {
		if ($event instanceof AppDisableEvent && $this->session->getUser() !== null) {
			$this->add([$event->getAppId()]);
		} elseif ($event instanceof AppEnableEvent && in_array($event->getAppId(), $this->ids(), true)) {
			$this->appConfig->setValueArray('aps_suite', self::KEY, array_values(array_diff($this->ids(), [$event->getAppId()])));
		}
	}
}
