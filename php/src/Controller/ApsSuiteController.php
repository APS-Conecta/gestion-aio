<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace AIO\Controller;

use AIO\Auth\AuthManager;
use AIO\Container\ContainerState;
use AIO\ContainerDefinitionFetcher;
use AIO\Docker\DockerActionManager;
use AIO\Data\ConfigurationManager;

/** What «Administración de la suite» asks AIO, one read-only answer per route, each checked against AIO's token. */
readonly class ApsSuiteController {
    public function __construct(
        private AuthManager $authManager,
        private ConfigurationManager $configurationManager,
        private DockerActionManager $dockerActionManager,
        private ContainerDefinitionFetcher $containerDefinitionFetcher,
    ) {
    }

    /**
     * 'missing' when the address container does not run, 'not published' when its last publish failed
     * (aps/images/address/address.py); null when neither, without a claim, or when Docker does not say.
     */
    private function AddressFault() : ?string {
        try {
            $container = $this->containerDefinitionFetcher->GetContainerById('nextcloud-aio-address');
            // AIO makes up a random secret where nobody set one.
            if (!str_contains($this->configurationManager->getRegisteredSecret('ACMEDNS_SERVER_URL'), '://')) {
                return null;
            }
            if ($container->GetRunningState() !== ContainerState::Running) {
                return 'missing';
            }
            // It publishes every 10 minutes.
            $log = explode("\n", trim($this->dockerActionManager->GetLogs($container->identifier, (string)(time() - 15 * 60))));
            return str_contains(end($log), 'address not published') ? 'not published' : null;
        } catch (\Exception $e) {
            error_log($e->getMessage());
            return null;
        }
    }

    /**
     * AIO's backup time (UTC, empty when no daily backup is set), its automatic updates and its daily backup, and what
     * keeps the claimed name from holding the server's address (AddressFault), or null when the token is not AIO's.
     *
     * @return array{address_fault: ?string, daily_backup_time: string, automatic_updates: bool, daily_backup: bool}|null
     */
    public function ReadSettings(string $token) : ?array {
        if (!$this->authManager->CheckToken($token)) {
            return null;
        }
        $time = $this->configurationManager->getDailyBackupTime();
        return [
            'address_fault' => $this->AddressFault(),
            'daily_backup_time' => $time,
            'automatic_updates' => $this->configurationManager->areAutomaticUpdatesEnabled(),
            'daily_backup' => $time !== '',
        ];
    }
}
