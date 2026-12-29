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
use AIO\Data\ApsComponents;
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
        private ApsComponents $components,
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
     * What the administrators hear of the Entrance: who else has 443 and 80, in the one sentence that both the suite app
     * and the repair command say ('shares'), null when nobody; whether that takes the suite away from whoever comes by a
     * card that hands no visitor back ('apart'); and when it last let the ports go unplanned, in seconds since 1970, and
     * for how long ('stopped'), null when it never did (aps/images/entrance/entrance.py, STATE).
     *
     * @return array{shares: ?string, apart: bool, stopped: ?array{at: int, seconds: int}}
     */
    public function Entrance() : array {
        $names = [];
        foreach ($this->Lines('others') as $line) {
            [$port, $name] = array_pad(explode(' ', $line, 2), 2, '');
            $names[$port] = $name ?: 'otro programa';
        }
        // docker cp reads one that does not run too
        $state = json_decode((string)shell_exec('docker cp nextcloud-aio-entrance:/entrance/state.json - 2> /dev/null | tar -xO 2> /dev/null'), true);
        // the suite's own pages are on 443
        $apart = !isset($names['443']) ? '' : match ($state['apart'] ?? '') {
            'some' => ' Quien entra por una VPN o una línea PPP llega al otro programa, no a la suite.',
            'all' => ' Todos entran por una VPN o una línea PPP, así que llegan al otro programa y nadie puede abrir la suite.',
            default => '',
        };
        [$at, $seconds] = array_pad((array)($state['stopped'] ?? []), 2, null);
        return [
            'shares' => $names === [] ? null : 'Este servidor comparte sus puertos con ' . implode(' y ', array_unique($names)) . '.' . $apart,
            'apart' => $apart !== '',
            'stopped' => is_int($at) && is_int($seconds) ? ['at' => $at, 'seconds' => $seconds] : null,
        ];
    }

    /**
     * AIO's backup time (UTC, empty when no daily backup is set), its automatic updates and its daily backup, and what
     * keeps the claimed name from holding the server's address (AddressFault), with what the server noted about its
     * updates: each time it went back to the release before, each night whose update waited because the backup failed,
     * and since when an update has not ended, in seconds since 1970; whether each container runs (Containers); the last
     * night (Night); where the backup goes (BackupDestination) and how the last one ended (LastBackup); its Components
     * (ApsComponents); and what there is to hear of the Entrance (Entrance). Null when the token is not AIO's.
     *
     * @return array{containers: ?array<string, bool>, night: ?array{ended: int, update: ?string}, address_fault: ?string, daily_backup_time: string, automatic_updates: bool, daily_backup: bool, backup_destination: string, last_backup: array{at: ?int, failed: bool}, went_back: list<array{at: int, from: string, to: string}>, held_back: list<int>, unfinished_update: ?int, components: array<string, array{on: bool, chosen: bool, refused: ?string}>, entrance: array{shares: ?string, apart: bool, stopped: ?array{at: int, seconds: int}}}|null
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
            'backup_destination' => $this->BackupDestination(),
            'last_backup' => $this->LastBackup(),
            'went_back' => $this->WentBack(),
            'held_back' => array_map(intval(...), $this->Lines('held-back')),
            'unfinished_update' => $this->UnfinishedUpdate(),
            'components' => $this->components->Read(),
            'entrance' => $this->Entrance(),
        ];
    }

    /**
     * Makes the one change $body names, a JSON object {"<name>": <value>}, and answers the settings after it. False, with
     * nothing changed, for any other body: another name, two of them or a value of another kind. Null when the token is
     * not AIO's. A new change is a line in the match below, and a Component is one in ApsComponents, whose choice waits
     * for the night; no key is ever one, nor the backup destination, which is tested first (MoveBackup).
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
            default => is_string($name) && $this->components->Choose($name, $change[$name]),
        };
        return $changed ? $this->ReadSettings($token) : false;
    }

    /**
     * The places on this server that may take the backup (aps/command/destination.py, list). False when the server does
     * not say, null when the token is not AIO's.
     *
     * @return array<string, mixed>|false|null
     */
    public function BackupPlaces(string $token) : array|false|null {
        return $this->authManager->CheckToken($token) ? $this->OnServer('list') : null;
    }

    /**
     * Tests the destination $body names, a JSON object, and only then sends the backup there: the destination, or why it
     * was refused (aps/command/destination.py, move). False when the server does not say, null when the token is not
     * AIO's.
     *
     * @return array<string, mixed>|false|null
     */
    public function MoveBackup(string $token, string $body) : array|false|null {
        return $this->authManager->CheckToken($token) ? $this->OnServer('move', $body) : null;
    }

    /** What the server answers. $asked, as a person typed it, goes in by a pipe alone: no shell and no command line sees it. */
    private function OnServer(string $command, string $asked = '') : array|false {
        $process = proc_open(['/aps/on-server.sh', 'destination.py', $command], [['pipe', 'r'], ['pipe', 'w']], $pipes);
        if ($process === false) {
            return false;
        }
        fwrite($pipes[0], $asked);
        fclose($pipes[0]);
        $answer = json_decode((string)stream_get_contents($pipes[1]), true);
        return proc_close($process) === 0 && is_array($answer) ? $answer : false;
    }

    /** A folder of the server or a remote repository, without the password its address may hold; empty when none is set. */
    private function BackupDestination() : string {
        $remote = preg_replace('~^(\w+://[^:@/]*):.*@~', '$1@', $this->configurationManager->borgRemoteRepo);
        return $this->configurationManager->borgBackupHostLocation ?: (string)$remote;
    }

    /**
     * When the last good backup was made, in seconds since 1970, null without one, and whether the last one failed, as
     * AIO's page says it.
     *
     * @return array{at: ?int, failed: bool}
     */
    private function LastBackup() : array {
        try {
            $failed = $this->configurationManager->backupMode === 'backup' && $this->dockerActionManager->GetBackupcontainerExitCode() > 0;
        } catch (\Exception $e) {
            error_log($e->getMessage());
            $failed = false;
        }
        $time = $this->configurationManager->getLastBackupTime(); // in UTC
        return ['at' => $time === '' ? null : (strtotime("$time UTC") ?: null), 'failed' => $failed];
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
