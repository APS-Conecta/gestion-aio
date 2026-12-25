<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Nobody's session ends because of time while a page is open: the 15 minutes the suite set on every server go, and
// Nextcloud's own defaults apply. It runs once, so what an administrator sets later stays, those same values included.
return static function (Settings $settings): void {
	$settings->forgetSystem('session_lifetime', 900);
	$settings->forgetSystem('session_keepalive', false);
};
