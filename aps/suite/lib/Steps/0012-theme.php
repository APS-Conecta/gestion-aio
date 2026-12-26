<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The APS brand, on the Safety list: every run sets it again, so the step always answers false. Theming says what the
// install hands over, in the colours of the release's brand token file, which the image puts in the theme folder, with
// the theme's logo and the dark violet as backdrop, light only. Nextcloud's own voice goes
// quiet: its announcements, first-login slides, usage survey and support apps, its help links, its «get your own free
// account» link, its update banners and its iOS app banner are off. «¿Contraseña olvidada?» opens the help page, which
// Nextcloud's web server serves from the theme folder, in place of Nextcloud's email reset, which then answers that
// reset is disabled: the suite sends no email, and a person gets a temporary password in person.
// Two settings are the administrator's to change: a new person's home starts empty instead of with Nextcloud's sample
// files, and the establishment's name, which the login page and the top bar show from site.css, and the help page. The
// image replaces every other file of the theme folder (aps/images/nextcloud/Dockerfile). Until the install hands the
// theming over, the server keeps the look it has.
return static function (Settings $settings): bool {
	$theming = json_decode($settings->answer('theming', '[]'), true);
	if ($theming === []) {
		return false;
	}
	$folder = \OC::$SERVERROOT . '/themes/apsconecta';
	$tokens = (string)@file_get_contents("$folder/brand/tokens.css");
	foreach (['primary_color' => '--aps-violet', 'background_color' => '--aps-violet-dark'] as $key => $token) {
		if (preg_match("/$token:\s*(#[0-9a-f]{6})\s*;/i", $tokens, $found) !== 1) {
			throw new RuntimeException("Nextcloud no encontró «{$token}» en «brand/tokens.css» del tema.");
		}
		$theming[$key] = $found[1];
	}
	$settings->app('aps_suite', 'establishment_name', $settings->answer('centre_short_name', ''));
	$name = $settings->answer('establishment_name', '');
	$page = (string)file_get_contents(__DIR__ . '/../contrasena.html');
	foreach ([
		'core/css/site.css' => ':root { --aps-establishment: "' . addcslashes($name, '\\"') . "\"; }\n",
		'contrasena.html' => str_replace('{establishment}', htmlspecialchars($name), $page),
	] as $file => $text) {
		if (@file_put_contents("$folder/$file", $text) === false) {
			throw new RuntimeException("Nextcloud no pudo escribir «{$file}» en el tema.");
		}
	}
	$settings->enforceSystem('theme', 'apsconecta');
	$settings->enforceSystem('enforce_theme', 'light');
	$settings->enforceSystem('knowledgebaseenabled', false);
	$settings->enforceSystem('simpleSignUpLink.shown', false);
	$settings->enforceSystem('updatechecker', false);
	$settings->enforceSystem('customclient_ios_appid', '');
	$settings->enforceSystem('lost_password_link', "https://{$settings->answer('address', '')}/themes/apsconecta/contrasena.html");
	$settings->system('skeletondirectory', '');
	foreach ($theming as $key => $value) {
		$settings->enforceApp('theming', $key, $value);
	}
	// theming:config also has browsers load what theming draws again. The backdrop is the background colour.
	$settings->enforceTheming('disable-user-theming', 'yes');
	$settings->enforceTheming('logo', "$folder/core/img/logo.svg");
	$settings->enforceTheming('logoheader', "$folder/core/img/logoheader.svg");
	$settings->enforceTheming('favicon', "$folder/brand/favicon.svg");
	$settings->enforceTheming('background', 'backgroundColor');
	foreach (['nextcloud_announcements', 'firstrunwizard', 'survey_client', 'support'] as $app) {
		$settings->disableApp($app);
	}
	return false;
};
