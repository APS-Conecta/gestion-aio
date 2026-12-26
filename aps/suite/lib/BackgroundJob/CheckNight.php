<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\BackgroundJob;

use OCA\ApsSuite\Aio;
use OCA\ApsSuite\NightCheck;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\Job;
use OCP\IAppConfig;
use OCP\IGroupManager;
use OCP\Notification\IManager;

/**
 * Checks the suite (NightCheck) once after each night, at any hour and with updates paused too, and tells every
 * administrator what is wrong: one notification for each check that fails, new each night, which goes once it passes.
 * AIO says when a night ended (note_night, Containers/mastercontainer/release-before.sh). When AIO has not answered for
 * a day, the check runs without it and says so.
 */
class CheckNight extends Job {
	private const CHECKED = 'night_checked';
	private const ANSWERED = '/tmp/aps-aio-answered';
	private const DAY = 86400;

	public function __construct(
		ITimeFactory $time,
		private Aio $aio,
		private IAppConfig $appConfig,
		private IGroupManager $groups,
		private IManager $notifications,
		private NightCheck $check,
	) {
		parent::__construct($time);
	}

	protected function run($argument): void {
		try {
			$aio = $this->aio->updates();
		} catch (\Throwable) {
			$aio = null;
		}
		if ($aio === null) {
			if ((@filemtime(self::ANSWERED) ?: $this->time->getTime()) > $this->time->getTime() - self::DAY) {
				is_file(self::ANSWERED) || touch(self::ANSWERED);
				return;
			}
		} else {
			touch(self::ANSWERED);
			$ended = $aio['night']['ended'] ?? 0;
			if ($ended <= $this->appConfig->getValueInt('aps_suite', self::CHECKED) || !UpdateStoreApps::over()) {
				return;
			}
			if (!$this->appConfig->hasKey('aps_suite', self::CHECKED)) {
				$this->check->takeAppsAsTheyAre();
			}
		}
		touch(self::ANSWERED);
		foreach ($this->check->faults($aio) as $name => $fault) {
			$notification = $this->notifications->createNotification()->setApp('aps_suite')->setObject('night', $name);
			$this->notifications->markProcessed($notification);
			if ($fault === null) {
				continue;
			}
			$notification->setSubject('wrong', $fault)->setDateTime($this->time->getDateTime());
			foreach ($this->groups->get('admin')->getUsers() as $administrator) {
				$this->notifications->notify((clone $notification)->setUser($administrator->getUID()));
			}
		}
		// Last: a run that is cut leaves the night unchecked, and who reads this finds the notifications sent
		if ($aio !== null) {
			$this->appConfig->setValueInt('aps_suite', self::CHECKED, $ended);
		}
	}
}
