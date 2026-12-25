<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The antivirus deletes what its background scan finds infected: upstream's start sets its infected-file action to
// only_log. On the Safety list: every run sets it again, so the step always answers false.
return static function (Settings $settings): bool {
	$settings->enforceApp('files_antivirus', 'av_infected_action', 'delete');
	return false;
};
