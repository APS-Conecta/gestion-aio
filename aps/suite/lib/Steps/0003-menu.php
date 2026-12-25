<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The custom menu (side_menu) wears the colour the install handed over, the brand's dark violet; until it does, the step
// stays pending.
return static function (Settings $settings): bool {
	$violet = $settings->answer('menu_color', '');
	if ($violet === '') {
		return false;
	}
	$settings->app('side_menu', 'background-color', $violet);
	$settings->app('side_menu', 'background-color-to', $violet);
	return true;
};
