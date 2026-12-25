<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Spanish for everyone, with Chile's formats: core's one Spanish translation (es) whatever the browser asks for, and
// the es_CL locale for dates, numbers and phone numbers.
return static function (Settings $settings): void {
	$settings->system('default_language', 'es');
	$settings->system('force_language', 'es');
	$settings->system('default_locale', 'es_CL');
	$settings->system('default_phone_region', 'CL');
};
