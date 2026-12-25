<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace AIO\Controller;

use AIO\Auth\AuthManager;
use AIO\Data\ConfigurationManager;

/** What «Administración de la suite» asks AIO, one read-only answer per route, each checked against AIO's token. */
readonly class ApsSuiteController {
    public function __construct(
        private AuthManager $authManager,
        private ConfigurationManager $configurationManager,
    ) {
    }

    /**
     * AIO's backup time (UTC, empty when no daily backup is set), its automatic updates and its daily backup, or null
     * when the token is not AIO's.
     *
     * @return array{daily_backup_time: string, automatic_updates: bool, daily_backup: bool}|null
     */
    public function ReadSettings(string $token) : ?array {
        if (!$this->authManager->CheckToken($token)) {
            return null;
        }
        $time = $this->configurationManager->getDailyBackupTime();
        return [
            'daily_backup_time' => $time,
            'automatic_updates' => $this->configurationManager->areAutomaticUpdatesEnabled(),
            'daily_backup' => $time !== '',
        ];
    }
}
