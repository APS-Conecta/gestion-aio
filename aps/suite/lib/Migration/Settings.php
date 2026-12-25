<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OC\Installer;
use OCA\Theming\Command\UpdateConfig;
use OCP\App\IAppManager;
use OCP\IAppConfig;
use OCP\ICertificateManager;
use OCP\IConfig;
use OCP\IGroupManager;
use Symfony\Component\Console\Input\ArrayInput;
use Symfony\Component\Console\Output\NullOutput;

/**
 * What a step may read and set. A setting changes only while it still holds the value the suite set before:
 * the suite records each value it sets, so one the administrator changed is kept. On a server where the install set it
 * before its step moved here there is no record: a value other than the step's is the administrator's, and is kept too.
 */
class Settings {
	private const SET = 'set';

	public function __construct(
		private IConfig $config,
		private IAppConfig $appConfig,
		private IAppManager $apps,
		private ICertificateManager $certificates,
		private Installer $installer,
		private IGroupManager $groups,
	) {
	}

	/** An answer the install handed to the Suite app, or $default. */
	public function answer(string $key, string $default): string {
		return $this->appConfig->getValueString('aps_suite', $key, $default);
	}

	public function system(string $key, string|int $value): void {
		$this->keep($key, $this->config->getSystemValue($key), $value, fn () => $this->config->setSystemValue($key, $value));
	}

	/** An app's setting (Nextcloud's own are the app «core»). */
	public function app(string $app, string $key, string $value): void {
		$this->keep("$app/$key", $this->appConfig->getValueString($app, $key), $value, fn () => $this->appConfig->setValueString($app, $key, $value));
	}

	/** The group $id, made when it is missing, and its display name. */
	public function group(string $id, string $name): void {
		// A name equal to the id is createGroup's own, left when the naming failed or the run was cut there: nobody chose it.
		$current = $this->groups->get($id)?->getDisplayName();
		$this->keep("group:$id", $current === $id ? null : $current, $name, function () use ($id, $name): void {
			// createGroup answers the group that is there already.
			if (!$this->groups->createGroup($id)?->setDisplayName($name)) {
				throw new \RuntimeException("Nextcloud no pudo crear el grupo «{$id}» o darle su nombre");
			}
		});
	}

	/** A $current of null is a thing that is not there or was never named, which nobody can have changed. */
	private function keep(string $id, mixed $current, string|int $value, callable $write): void {
		$set = json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
		if ($current !== null && $current !== ($set[$id] ?? ($current === '' ? '' : $value))) {
			return;
		}
		$write();
		$set[$id] = $value;
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode($set));
	}

	/** A system setting of the safety list: always set to $value, whatever an administrator put there. */
	public function enforceSystem(string $key, string|int|bool $value): void {
		$this->config->setSystemValue($key, $value);
	}

	/** Deletes a system setting the suite does not set any more, while it holds $value, the one the suite set. */
	public function forgetSystem(string $key, int|bool $value): void {
		if ($this->config->getSystemValue($key) === $value) {
			$this->config->deleteSystemValue($key);
		}
	}

	/** An app's setting of the safety list: always set to $value, whatever an administrator put there. */
	public function enforceApp(string $app, string $key, string $value): void {
		$this->appConfig->setValueString($app, $key, $value);
	}

	/**
	 * A theming setting or image of the safety list, by the key and value `occ theming:config` takes. The command runs in
	 * this process: `occ upgrade` runs the steps in maintenance mode, where a child occ loads no app commands.
	 */
	public function enforceTheming(string $key, string $value): void {
		$input = new ArrayInput(['key' => $key, 'value' => $value]);
		if (\OCP\Server::get(UpdateConfig::class)->run($input, new NullOutput()) !== 0) {
			throw new \RuntimeException("Nextcloud no pudo completar «occ theming:config {$key}».");
		}
	}

	/** `occ upgrade` runs the steps in maintenance mode, where a child occ loads no app commands. */
	public function inMaintenance(): bool {
		return $this->config->getSystemValueBool('maintenance');
	}

	public function appEnabled(string $app): bool {
		return $this->apps->isEnabledForAnyone($app);
	}

	/** Runs an occ command as a separate process, so a command of an app that came after this process started is there. */
	public function occ(string ...$args): void {
		$command = array_map('escapeshellarg', [PHP_BINARY, \OC::$SERVERROOT . '/occ', ...$args]);
		exec(implode(' ', $command) . ' >/dev/null 2>&1', $output, $code);
		if ($code !== 0) {
			throw new \RuntimeException("Nextcloud no pudo completar «occ {$args[0]}».");
		}
	}

	/** Nextcloud trusts the issuer certificate $pem as $name, unless it already trusts a certificate of that name. */
	public function trustCertificate(string $name, string $pem): void {
		foreach ($this->certificates->listCertificates() as $certificate) {
			if ($certificate->getName() === $name) {
				return;
			}
		}
		$this->certificates->addCertificate($pem, $name);
	}

	public function enableApp(string $app): void {
		// What `occ app:enable` does: a shipped app that was never enabled has no installed version until installApp.
		if (!$this->installer->isDownloaded($app)) {
			$this->installer->downloadApp($app);
		}
		$this->installer->installApp($app);
		$this->apps->enableApp($app);
	}

	public function disableApp(string $app): void {
		if ($this->appEnabled($app)) {
			$this->apps->disableApp($app);
		}
	}
}
