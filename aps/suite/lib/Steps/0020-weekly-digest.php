<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Intranet;
use OCA\ApsSuite\Migration\Settings;
use OCP\Server;

// «IA» makes its preset Bulletin, «Resumen del establecimiento»: every Monday, for every staff member, from «Protocolos y
// normativa» (../folders.json) and the avisos, and the Jefaturas edit it. It runs once, so a digest they deleted stays
// gone, and waits for «IA» and for the Intranet, which the welcome step sets up just before. In maintenance mode, where
// «IA»'s commands are not there either, it leaves itself to the job that step adds.
return static function (Settings $settings): bool {
	if (!$settings->appEnabled('ia') || !Server::get(Intranet::class)->ready() || $settings->inMaintenance()) {
		return false;
	}
	$settings->occ('ia:bulletin:preset', Intranet::JEFATURAS, 'Protocolos y normativa', Intranet::AVISOS);
	return true;
};
