<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

/** An occ command that failed. What it said may name a person, so it is apart from the message, which goes to Nextcloud's log. */
class CommandFailed extends \RuntimeException {
	public function __construct(
		string $command,
		public readonly string $said,
	) {
		parent::__construct("Nextcloud no pudo completar «occ {$command}».");
	}
}
