<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The issuers of AIO's own folder of trusted CAs, which AIO mounts here only when it has one (a test build's Let's
// Encrypt staging roots), as AIO's own start leaves them out of what Nextcloud trusts. A release has none.
return static function (Settings $settings): void {
	if (getenv('TRUSTED_CACERTS_DIR') === false || getenv('TRUSTED_CACERTS_DIR') === '') {
		return;
	}
	foreach (glob('/usr/local/share/ca-certificates/*.crt') ?: [] as $file) {
		$settings->trustCertificate(basename($file), (string)file_get_contents($file));
	}
};
