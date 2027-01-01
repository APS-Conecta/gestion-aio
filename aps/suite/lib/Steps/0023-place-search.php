<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The place search (ADR 0011), as Territorio's server reaches it inside the suite.
return static function (Settings $settings): void {
	$settings->app('territorio', 'place_search_url', 'http://nextcloud-aio-places:2322/');
};
