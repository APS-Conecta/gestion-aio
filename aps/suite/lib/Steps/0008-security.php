<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Sessions on shared clinical workstations, and the audit log: no «Recordarme» (a lifetime of 0 hides it and refuses
// it), a session ends after 15 minutes without use (no keepalive renews it from an open tab), and admin_audit records
// administrative actions.
return static function (Settings $settings): void {
	$settings->enableApp('admin_audit');
	$settings->enforceSystem('remember_login_cookie_lifetime', 0);
	$settings->enforceSystem('session_lifetime', 900);
	$settings->enforceSystem('session_keepalive', false);
};
