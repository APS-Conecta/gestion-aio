<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// Nextcloud's own Office entry on for everyone, with Euro-Office as its editor. Staff's browsers reach Euro-Office at
// the suite's name; Nextcloud and Euro-Office reach each other on the suite's network, as AIO wires Collabora.
// It always answers false: Euro-Office's own page stores all of its settings with a type of its own, whichever the
// administrator changed, and the next run puts those back.
return static function (Settings $settings): bool {
	$odf = json_encode(['odt' => true, 'ods' => true, 'odp' => true]);
	$settings->app('office', 'enabled', 'yes');
	// ODF opens and edits (lossy) in Euro-Office; OOXML keeps the connector's default.
	$settings->app('eurooffice', 'defFormats', $odf);
	$settings->app('eurooffice', 'editFormats', $odf);
	// The same tab, under the suite's top bar: sameTab off or enableSharing on opens a new tab.
	$settings->app('eurooffice', 'sameTab', 'true');
	$settings->app('eurooffice', 'enableSharing', 'false');
	$settings->app('eurooffice', 'DocumentServerInternalUrl', 'http://nextcloud-aio-eurooffice/');
	$settings->app('eurooffice', 'StorageUrl', 'http://nextcloud-aio-apache.nextcloud-aio:23973/');
	return false;
};
