<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

// The establishment step once more, for a server that ran it before it wrote Farmacia's setting. What an administrator
// changed stays, and on a new server it changes nothing.
return require __DIR__ . '/0009-establishment.php';
