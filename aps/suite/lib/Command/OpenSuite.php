<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Command;

use OCA\ApsSuite\AccountsReview;
use OCA\ApsSuite\History;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;

/** The way out of the Accounts review from the server's console, for `sudo aps-conecta cuentas`. */
class OpenSuite extends Command {
	public function __construct(
		private AccountsReview $review,
		private History $history,
	) {
		parent::__construct('aps_suite:open');
	}

	protected function execute(InputInterface $input, OutputInterface $output): int {
		if ($this->review->pending()) {
			$this->review->open();
			$this->history->add('La suite se abrió para todos desde la consola del servidor, sin revisar las cuentas de la copia restaurada.');
		}
		return 0;
	}
}
