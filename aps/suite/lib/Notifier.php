<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\IAppConfig;
use OCP\IURLGenerator;
use OCP\Notification\AlreadyProcessedException;
use OCP\Notification\INotification;
use OCP\Notification\INotifier;
use OCP\Notification\UnknownNotificationException;

/**
 * Shows what the check after the night told an administrator (BackgroundJob\CheckNight), and «IA»'s step (LocalAi), in
 * their own Spanish.
 */
class Notifier implements INotifier {
	public function __construct(
		private IURLGenerator $url,
		private IAppConfig $config,
	) {
	}

	public function getID(): string {
		return 'aps_suite';
	}

	public function getName(): string {
		return 'Administración de la suite';
	}

	public function prepare(INotification $notification, string $languageCode): INotification {
		if ($notification->getApp() !== 'aps_suite') {
			throw new UnknownNotificationException();
		}
		if ($notification->getObjectId() === 'card') {
			// Once the Model is changed, on «IA»'s page too, there is nothing left to offer.
			if ($this->config->getValueString(LocalAi::CONNECTOR, 'default_completion_model_id', lazy: true) !== $notification->getSubjectParameters()['used']) {
				throw new AlreadyProcessedException();
			}
			$notification->setLink($this->url->linkToRouteAbsolute('ia.page.index') . '#configuracion');
		}
		return $notification
			->setIcon($this->url->getAbsoluteURL($this->url->imagePath('core', 'actions/error.svg')))
			->setParsedSubject($notification->getSubjectParameters()['wrong'])
			->setParsedMessage($notification->getSubjectParameters()['remedy']);
	}
}
