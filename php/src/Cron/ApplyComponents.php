<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// Turns on or off the Components an administrator chose in «Administración de la suite» since the last night.

declare(strict_types=1);

require __DIR__ . '/../../vendor/autoload.php';

\AIO\DependencyInjection::GetContainer()->get(\AIO\Data\ApsComponents::class)->Apply();
