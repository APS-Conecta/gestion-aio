<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Listener;

use OCP\EventDispatcher\Event;
use OCP\EventDispatcher\IEventListener;
use OCP\Util;

/**
 * Every page loads the theme's site.css, which holds the establishment's name, at an address of its content: a browser
 * keeps it while the name stays. The page gives the address since each start puts the theme's other stylesheets back.
 *
 * @template-implements IEventListener<Event>
 */
class EstablishmentName implements IEventListener {
	public function handle(Event $event): void {
		$sheet = '/themes/apsconecta/core/css/site.css';
		$version = @md5_file(\OC::$SERVERROOT . $sheet);
		if ($version !== false) {
			Util::addHeader('link', ['rel' => 'stylesheet', 'href' => \OC::$WEBROOT . "$sheet?v=$version"]);
		}
	}
}
