<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace AIO\Controller;

use AIO\Auth\AuthManager;
use AIO\Container\Container;
use AIO\Container\ContainerState;
use AIO\ContainerDefinitionFetcher;
use AIO\Docker\DockerActionManager;
use AIO\Data\ConfigurationManager;
use AIO\Data\DataConst;

/** What «Administración de la suite» asks AIO and the changes it may make there, each checked against AIO's token. */
readonly class ApsSuiteController {
    /** What the night and the repair command write about updates (Containers/mastercontainer/release-before.sh). */
    private const string UPDATES = '/mnt/docker-aio-config/release-before';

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
     * The containers AIO would run, the components not chosen left out, from its top one through its dependencies, as it
     * starts the suite.
     *
     * @return array<string, Container> by name
     */
    public function SuiteContainers() : array {
        $containers = [];
        $queue = ['nextcloud-aio-apache'];
        while ($queue !== []) {
            $id = array_shift($queue);
            if (!isset($containers[$id])) {
                $containers[$id] = $this->containerDefinitionFetcher->GetContainerById($id);
                array_push($queue, ...$containers[$id]->dependsOn);
            }
        }
        return $containers;
    }

    /**
     * Whether each of the suite's containers runs, and does not start again and again; null when Docker does not say.
     *
     * @return ?array<string, bool>
     */
    private function Containers() : ?array {
        try {
            return array_map(static fn(Container $container): bool => $container->GetRunningState() === ContainerState::Running
                && $container->GetRestartingState() !== ContainerState::Restarting, $this->SuiteContainers());
        } catch (\Exception $e) {
            error_log($e->getMessage());
            return null;
        }
    }

    /**
     * When the last night ended, in seconds since 1970, and what its update left: 'current', 'behind' a newer release that
     * was not downloaded, 'unread' when the registry did not answer, or null when it had none. Null before the first.
     *
     * @return ?array{ended: int, update: ?string}
     */
    private function Night() : ?array {
        $night = explode(' ', $this->Lines('night')[0] ?? '');
        return $night[0] === '' ? null : ['ended' => (int)$night[0], 'update' => ($night[1] ?? '') ?: null];
    }

    /**
     * AIO's backup time (UTC, empty when no daily backup is set), its automatic updates and its daily backup, and what
     * keeps the claimed name from holding the server's address (AddressFault), with what the server noted about its
     * updates: each time it went back to the release before, each night whose update waited because the backup failed,
     * and since when an update has not ended, in seconds since 1970; whether each container runs (Containers); and the
     * last night (Night). Null when the token is not AIO's.
     *
     * @return array{containers: ?array<string, bool>, night: ?array{ended: int, update: ?string}, address_fault: ?string, daily_backup_time: string, automatic_updates: bool, daily_backup: bool, went_back: list<array{at: int, from: string, to: string}>, held_back: list<int>, unfinished_update: ?int}|null
     */
    public function ReadSettings(string $token) : ?array {
        if (!$this->authManager->CheckToken($token)) {
            return null;
        }
        $time = $this->configurationManager->getDailyBackupTime();
        return [
            'address_fault' => $this->AddressFault(),
            'containers' => $this->Containers(),
            'night' => $this->Night(),
            'daily_backup_time' => $time,
            'automatic_updates' => $this->configurationManager->areAutomaticUpdatesEnabled(),
            'daily_backup' => $time !== '',
            'went_back' => $this->WentBack(),
            'held_back' => array_map(intval(...), $this->Lines('held-back')),
            'unfinished_update' => $this->UnfinishedUpdate(),
        ];
    }

    /**
     * Makes the one change $body names, a JSON object {"<name>": <value>}, and answers the settings after it. False, with
     * nothing changed, for any other body: another name, two of them or a value of another kind. Null when the token is
     * not AIO's. A new change is a line in the match below; no key and no backup destination is ever one.
     *
     * @return array<string, mixed>|false|null
     */
    public function ChangeSetting(string $token, string $body) : array|false|null {
        if (!$this->authManager->CheckToken($token)) {
            return null;
        }
        $change = json_decode($body, true);
        $name = is_array($change) && count($change) === 1 ? array_key_first($change) : null;
        $changed = match ($name) {
            'automatic_updates' => is_bool($change[$name]) && $this->SetDailyBackup($this->configurationManager->getDailyBackupTime(), $change[$name]),
            'daily_backup_time' => $this->IsNewTime($change[$name]) && $this->SetDailyBackup($change[$name], $this->configurationManager->areAutomaticUpdatesEnabled()),
            default => false,
        };
        return $changed ? $this->ReadSettings($token) : false;
    }

    /** HH:MM in UTC. None while the night runs: a new time restarts cron.sh, which would begin the night a second time. */
    private function IsNewTime(mixed $time) : bool {
        return is_string($time) && preg_match('/^([01]\d|2[0-3]):[0-5]\d$/D', $time) === 1 && !$this->configurationManager->isDailyBackupRunning();
    }

    /** AIO keeps the backup's time and its switch for automatic updates together: without a daily backup there is neither. */
    private function SetDailyBackup(string $time, bool $updates) : bool {
        if ($this->configurationManager->getDailyBackupTime() === '') {
            return false;
        }
        $successNotification = (explode("\n", (string)file_get_contents(DataConst::GetDailyBackupTimeFile()))[2] ?? '') !== 'successNotificationsAreNotEnabled';
        $this->configurationManager->setDailyBackupTime($time, $updates, $successNotification);
        return true;
    }

    /** @return list<array{at: int, from: string, to: string}> */
    private function WentBack() : array {
        $wentBack = [];
        foreach ($this->Lines('history') as $line) {
            [$at, $from, $to] = array_pad(explode(' ', $line), 3, '');
            $wentBack[] = ['at' => (int)$at, 'from' => $from, 'to' => $to];
        }
        return $wentBack;
    }

    /** The record says «updating» from that night's backup until the suite answers after it. */
    private function UnfinishedUpdate() : ?int {
        $record = $this->Lines('record');
        if (!in_array('updating=yes', $record, true)) {
            return null;
        }
        preg_match('/^backup=(\d{8}_\d{6})/m', implode("\n", $record), $backup);
        return strtotime(str_replace('_', 'T', $backup[1] ?? '') . 'Z') ?: null;
    }

    /** @return list<string> */
    private function Lines(string $file) : array {
        return @file(self::UPDATES . '/' . $file, FILE_IGNORE_NEW_LINES | FILE_SKIP_EMPTY_LINES) ?: [];
    }
}
