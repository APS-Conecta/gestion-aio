<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// No «Recordarme» on shared clinical workstations (a lifetime of 0 hides it and refuses it), and the audit log:
// admin_audit records administrative actions.
return static function (Settings $settings): void {
	$settings->enableApp('admin_audit');
	$settings->enforceSystem('remember_login_cookie_lifetime', 0);
};
