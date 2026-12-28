<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Command;

use OCA\ApsSuite\Migration\Steps;
use Symfony\Component\Console\Command\Command;
use Symfony\Component\Console\Input\InputArgument;
use Symfony\Component\Console\Input\InputInterface;
use Symfony\Component\Console\Output\OutputInterface;

/** The pending steps, or one of them, run by the Provisionador once it has handed its answers over. */
class RunSteps extends Command {
	public function __construct(
		private Steps $steps,
	) {
		parent::__construct('aps_suite:steps');
	}

	protected function configure(): void {
		$this->addArgument('step', InputArgument::OPTIONAL, 'One step alone, by its id');
	}

	protected function execute(InputInterface $input, OutputInterface $output): int {
		$failed = $this->steps->pending($input->getArgument('step'));
		$output->writeln($failed, OutputInterface::OUTPUT_RAW);
		return $failed === [] ? 0 : 1;
	}
}
