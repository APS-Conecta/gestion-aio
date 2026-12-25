<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Deck, Notes and Tasks, which AIO's startup apps added to a server installed with a release up to v1.4.0 and the suite
// never chose (gestion-aio#296), go once, data and all, by Nextcloud's own removal: one an administrator installs later
// stays. The wizard asks for it only at an upgrade, with the answer `startup_apps`: a server without that answer, such as
// a restored one, keeps them.
return static function (Settings $settings): bool {
	if ($settings->inMaintenance()) {
		return false;
	}
	$remove = $settings->answer('startup_apps', '') === 'remove' ? ['deck', 'notes', 'tasks'] : [];
	foreach ($remove as $app) {
		if (is_dir(\OC::$SERVERROOT . "/custom_apps/$app")) {
			$settings->occ('app:remove', $app);
		}
	}
	return true;
};
