<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Settings;

use OCP\IURLGenerator;
use OCP\Settings\IIconSection;

/** «Administración de la suite» in the list of Nextcloud's administration settings, right after «Vista general». */
class Section implements IIconSection {
	public function __construct(
		private IURLGenerator $url,
	) {
	}

	public function getID(): string {
		return 'aps_suite';
	}

	public function getName(): string {
		return 'Administración de la suite';
	}

	public function getPriority(): int {
		return 0;
	}

	public function getIcon(): string {
		return $this->url->imagePath('core', 'actions/settings-dark.svg');
	}
}
