<?php
// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// What everyone but an administrator sees while the Accounts review is pending (lib/Door.php).
/** @var array $_ */
?>
<div class="guest-box">
	<h2>La suite se está revisando</h2>
	<p>Se restauró una copia de seguridad. Antes de abrir la suite para todos, un administrador tiene que revisar las cuentas.</p>
	<p>No tienes que hacer nada: esta página se actualiza sola.</p>
	<p><a class="button" href="<?php p($_['link']); ?>"><?php p($_['label']); ?></a></p>
</div>
