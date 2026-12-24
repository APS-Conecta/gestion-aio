<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The centre's timezone for Nextcloud's server-side clocks and its logs (both are UTC otherwise).
return static function (Settings $settings): void {
	$zone = $settings->answer('timezone', 'America/Santiago');
	$settings->system('default_timezone', $zone);
	$settings->system('logtimezone', $zone);
};
