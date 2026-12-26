<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace AIO\Data;

/**
 * The Components an administrator turns on or off in «Administración de la suite». AIO's own switches say which run; a
 * choice waits beside them until the night applies it (Cron/ApplyComponents.php), so that by day they match what runs.
 */
readonly class ApsComponents {
    /** Each one's switch in AIO's configuration, with its value on and its value off. A new Component is one more line. */
    private const array SWITCHES = [
        'talk' => ['isTalkEnabled', true, false],
        'eurooffice' => ['officeSuite', OfficeSuite::Eurooffice, OfficeSuite::None],
        'clamav' => ['isClamavEnabled', true, false],
        'fulltextsearch' => ['isFulltextsearchEnabled', true, false],
    ];

    /** @param string $root what the paths of the server's own files begin with */
    public function __construct(
        private ConfigurationManager $configurationManager,
        private string $root = '',
        private ?string $architecture = null,
    ) {
    }

    /**
     * Each Component: whether AIO has it on, whether it will be on after the next night, and why this server cannot turn
     * it on, null when it can.
     *
     * @return array<string, array{on: bool, chosen: bool, refused: ?string}>
     */
    public function Read() : array {
        $components = [];
        foreach (array_keys(self::SWITCHES) as $name) {
            $on = $this->IsOn($name);
            $components[$name] = [
                'on' => $on,
                'chosen' => $this->configurationManager->apsChosenComponents[$name] ?? $on,
                'refused' => $this->Refused($name),
            ];
        }
        return $components;
    }

    /** Keeps the choice for the next night. False, with nothing kept, when no night comes or the server cannot run it. */
    public function Choose(string $name, mixed $on) : bool {
        if (!is_bool($on) || !isset(self::SWITCHES[$name]) || $this->configurationManager->getDailyBackupTime() === '') {
            return false;
        }
        $chosen = $this->configurationManager->apsChosenComponents;
        unset($chosen[$name]);
        if ($on !== $this->IsOn($name)) {
            if ($on && $this->Refused($name) !== null) {
                return false;
            }
            $chosen[$name] = $on;
        }
        $this->configurationManager->apsChosenComponents = $chosen;
        return true;
    }

    /** Turns AIO's switches to what was chosen, while the suite is stopped: AIO starts the containers its switches name. */
    public function Apply() : void {
        $chosen = $this->configurationManager->apsChosenComponents;
        if ($chosen === []) {
            return;
        }
        $this->configurationManager->startTransaction();
        foreach (array_intersect_key(self::SWITCHES, $chosen) as $name => [$switch, $on, $off]) {
            $this->configurationManager->$switch = $chosen[$name] ? $on : $off;
        }
        $this->configurationManager->apsChosenComponents = [];
        $this->configurationManager->commitTransaction();
    }

    private function IsOn(string $name) : bool {
        [$switch, $on] = self::SWITCHES[$name];
        return $this->configurationManager->$switch === $on;
    }

    /** The installer's own least, which counts every Component, and AIO's one limit: no search without seccomp. */
    private function Refused(string $name) : ?string {
        $architecture = $this->architecture ?? php_uname('m');
        if ($architecture !== 'x86_64') {
            return "Este servidor tiene un procesador $architecture y este componente necesita uno x86_64.";
        }
        $memory = (int)ceil($this->Number('/proc/meminfo', '/^MemTotal:\s+(\d+)/m') / 1048576);
        $least = $this->Number('/aps/bootstrap/install.sh', '/^MIN_MEMORY_GIB=(\d+)$/m');
        if ($memory < $least) {
            return "Este servidor tiene $memory GiB de memoria y este componente necesita uno con al menos $least GiB.";
        }
        $cpus = preg_match_all('/^processor\s*:/m', (string)file_get_contents("$this->root/proc/cpuinfo"));
        $least = $this->Number('/aps/bootstrap/install.sh', '/^MIN_CPUS=(\d+)$/m');
        if ($cpus < $least) {
            return "Este servidor tiene $cpus núcleo(s) de CPU y este componente necesita uno con al menos $least.";
        }
        if ($name === 'fulltextsearch' && $this->configurationManager->collaboraSeccompDisabled) {
            return 'Este componente no funciona en un servidor configurado sin seccomp (COLLABORA_SECCOMP_DISABLED).';
        }
        return null;
    }

    private function Number(string $file, string $pattern) : int {
        preg_match($pattern, (string)file_get_contents($this->root . $file), $found);
        return (int)($found[1] ?? 0);
    }
}
