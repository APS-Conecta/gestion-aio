<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

// Nextcloud's coding standard, as its README sets it up (rule 13 of «Estándares de código»), over our own PHP under aps/.
require_once './vendor/autoload.php';

use Nextcloud\CodingStandard\Config;

$config = new Config();
$config
	->getFinder()
	->ignoreVCSIgnored(true)
	->notPath('node_modules')
	->notPath('vendor')
	->in(__DIR__);
return $config;
