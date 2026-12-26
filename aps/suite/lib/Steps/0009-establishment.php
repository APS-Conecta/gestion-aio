<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

use OCA\ApsSuite\Migration\Settings;

// The Centro as the apps read it from their app settings, which they never write: Estadística's DEIS code, type and
// comuna's CUT, and the short name of Recursos Humanos and of Farmacia, whose printed sheets it heads. Until the install
// hands a Centro over, the step stays pending and the server keeps what it holds.
// Estadística reads a code that is not six digits as no establishment and says nothing, so the step stops instead.
return static function (Settings $settings): bool {
	$code = $settings->answer('centre_code', '');
	if ($code === '') {
		return false;
	}
	if (!preg_match('/^[0-9]{6}$/', $code)) {
		throw new RuntimeException("El código DEIS del establecimiento, «{$code}», no tiene seis dígitos.");
	}
	$settings->app('estadistica', 'deis_code', $code);
	$settings->app('estadistica', 'establishment_type', $settings->answer('centre_type', ''));
	$settings->app('estadistica', 'comuna_cut', $settings->answer('centre_comuna_cut', ''));
	$settings->app('recursos_humanos', 'establishment', $settings->answer('centre_short_name', ''));
	$settings->app('farmacia', 'establishment', $settings->answer('centre_short_name', ''));
	return true;
};
