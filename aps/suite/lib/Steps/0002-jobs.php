<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Background jobs run from AIO's cron, and Nextcloud's heavy daily jobs in a night window that closes before the
// nightly backup stops the suite: it opens at this hour (UTC) for four hours, 21:00 or 22:00 in continental Chile.
// The thin Nextcloud image (aps/images/nextcloud/Dockerfile) names the same hour; aps/gates/maintenance_window.py
// holds the two equal.
return static function (Settings $settings): void {
	$settings->app('core', 'backgroundjobs_mode', 'cron');
	$settings->system('maintenance_window_start', 1);
};
