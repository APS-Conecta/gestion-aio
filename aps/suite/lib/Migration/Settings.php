<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Migration;

use OC\Installer;
use OC\SystemConfig;
use OCA\Theming\Command\UpdateConfig;
use OCA\Theming\ImageManager;
use OCP\App\IAppManager;
use OCP\Files\NotFoundException;
use OCP\IAppConfig;
use OCP\ICertificateManager;
use OCP\IConfig;
use OCP\IGroupManager;
use Psr\Log\LoggerInterface;
use Symfony\Component\Console\Input\ArrayInput;
use Symfony\Component\Console\Output\NullOutput;

/**
 * What a step may read and set. A setting changes only while it still holds the value the suite set before:
 * the suite records each value it sets, so one the administrator changed is kept. On a server where the install set it
 * before its step moved here there is no record: a value other than the step's is the administrator's, and is kept too.
 * Without a record turnOffApp turns the app off once whatever it holds: Nextcloud ships it on, and an administrator's
 * choice cannot be told from that.
 * The Safety list's settings (enforce…, enableApp, disableApp) are set whatever the administrator put there, and
 * Nextcloud's log says which of the administrator's changes that undid.
 */
class Settings {
	private const SET = 'set';
	/** The Safety list's settings that the last run of the steps set. */
	public const ENFORCED = 'enforced';
	/** The most characters of what a failed command said that are kept. */
	private const SAID = 1000;

	public function __construct(
		private IConfig $config,
		private IAppConfig $appConfig,
		private IAppManager $apps,
		private ICertificateManager $certificates,
		private Installer $installer,
		private IGroupManager $groups,
		private LoggerInterface $logger,
	) {
	}

	/** An answer the install handed to the Suite app, or $default. */
	public function answer(string $key, string $default): string {
		return $this->appConfig->getValueString('aps_suite', $key, $default);
	}

	public function system(string $key, string|int $value): void {
		$this->keep($key, $this->config->getSystemValue($key), $value, fn () => $this->config->setSystemValue($key, $value));
	}

	/**
	 * An app's setting (Nextcloud's own are the app «core»). One the app stored with a type of its own goes back to
	 * $value: an app's page stores all of its settings so, and Nextcloud neither reads nor writes them as text.
	 */
	public function app(string $app, string $key, string $value): void {
		$typed = $this->appConfig->hasKey($app, $key, null) && !in_array($this->appConfig->getValueType($app, $key), [IAppConfig::VALUE_MIXED, IAppConfig::VALUE_STRING], true);
		if ($typed) {
			$this->appConfig->deleteKey($app, $key);
		}
		$this->keep("$app/$key", $typed ? null : $this->appConfig->getValueString($app, $key, lazy: true), $value, fn () => $this->appConfig->setValueString($app, $key, $value));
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
		if ($current !== null && $this->changed($id, $current, $value)) {
			return;
		}
		$write();
		$this->record($id, $value);
	}

	/** Runs $write whatever the setting $id holds, as $read tells. $shipped is Nextcloud's own value, which nobody chose. */
	private function enforce(string $id, callable $read, callable $write, string $shipped = ''): void {
		$before = $read();
		$write();
		$after = $read();
		if ($before !== $after && $this->changed($id, $before, $after, $shipped)) {
			$this->logger->warning("La suite volvió a poner «{$id}» en el valor que fija en cada actualización.", ['app' => 'aps_suite']);
		}
		$this->record($id, $after);
		$this->appConfig->setValueArray('aps_suite', self::ENFORCED, [...$this->appConfig->getValueArray('aps_suite', self::ENFORCED), $id]);
	}

	/**
	 * The Safety list's settings that no longer hold what the last run of the steps left. The theme's are not among them:
	 * the login page shows whether they do.
	 *
	 * @return list<string>
	 */
	public function changedSince(): array {
		return array_values(array_filter($this->appConfig->getValueArray('aps_suite', self::ENFORCED), function (string $id): bool {
			[$app, $key] = array_pad(explode('/', $id, 2), 2, null);
			return $app !== 'theme' && $app !== 'theming'
				&& ($key === null ? $this->config->getSystemValue($id) : $this->appConfig->getValueString($app, $key)) !== $this->recorded()[$id];
		}));
	}

	/** Whether $current is the administrator's: not what the suite recorded or, without a record, neither $value nor $shipped. */
	private function changed(string $id, mixed $current, mixed $value, string $shipped = ''): bool {
		return $current !== ($this->recorded()[$id] ?? ($current === $shipped ? $shipped : $value));
	}

	private function recorded(): array {
		return json_decode($this->appConfig->getValueString('aps_suite', self::SET, '{}'), true);
	}

	private function record(string $id, mixed $value): void {
		$this->appConfig->setValueString('aps_suite', self::SET, json_encode([...$this->recorded(), $id => $value]));
	}

	/** A system setting of the Safety list: always set to $value, whatever an administrator put there. */
	public function enforceSystem(string $key, string|int|bool $value): void {
		$this->enforce($key, fn () => $this->config->getSystemValue($key), fn () => $this->config->setSystemValue($key, $value));
	}

	/** Deletes a system setting the suite does not set any more, while it holds $value, the one the suite set. */
	public function forgetSystem(string $key, int|bool $value): void {
		if ($this->config->getSystemValue($key) === $value) {
			$this->config->deleteSystemValue($key);
		}
	}

	/** An app's setting of the Safety list: always set to $value, whatever an administrator put there. */
	public function enforceApp(string $app, string $key, string $value): void {
		$this->enforce("$app/$key", fn () => $this->appConfig->getValueString($app, $key), fn () => $this->appConfig->setValueString($app, $key, $value));
	}

	/**
	 * A theming setting or image of the Safety list, by the key and value `occ theming:config` takes. The command runs in
	 * this process: `occ upgrade` runs the steps in maintenance mode, where a child occ loads no app commands.
	 */
	public function enforceTheming(string $key, string $value): void {
		$this->enforce("theming/$key", fn () => $this->theming($key), function () use ($key, $value): void {
			$input = new ArrayInput(['key' => $key, 'value' => $value]);
			if (\OCP\Server::get(UpdateConfig::class)->run($input, new NullOutput()) !== 0) {
				throw new \RuntimeException("Nextcloud no pudo completar «occ theming:config {$key}».");
			}
		});
	}

	/** What theming holds under a key of `occ theming:config`: an image's hash or, where there is no image, the setting. */
	private function theming(string $key): mixed {
		try {
			return hash('sha256', \OCP\Server::get(ImageManager::class)->getImage($key)->getContent());
		} catch (NotFoundException) {
			$settings = $this->appConfig->getAllValues('theming');
			return $settings["{$key}Mime"] ?? $settings[$key] ?? '';
		}
	}

	/** `occ upgrade` runs the steps in maintenance mode, where a child occ loads no app commands. */
	public function inMaintenance(): bool {
		return $this->config->getSystemValueBool('maintenance');
	}

	/**
	 * Whether the app is on: enabled for anyone, so one an administrator limited to a group is on, as the wizard counts
	 * it too (aps/provisionador/apps.py, `enabled`).
	 */
	public function appEnabled(string $app): bool {
		return $this->apps->isEnabledForAnyone($app);
	}

	/**
	 * Runs an occ command as a separate process, so a command of an app that came after this process started is there. The
	 * value of each option (--name=value) is masked in what the command said; a secret is never passed as an argument.
	 */
	public function occ(string ...$args): void {
		$command = implode(' ', array_map('escapeshellarg', [PHP_BINARY, \OC::$SERVERROOT . '/occ', ...$args]));
		// With no columns Symfony cuts no word of an error. The last lines are enough of a command that says a lot, as the
		// index's does; its exit code comes after them.
		exec("{ COLUMNS=0 $command 2>&1; printf '\\n%s' $?; } | tail -n 200", $lines);
		if (array_pop($lines) !== '0') {
			throw new CommandFailed($args[0], $this->said($args, implode("\n", $lines)));
		}
	}

	/** The part of $output, what the failed command $args said, that tells why, with no secret in it. */
	private function said(array $args, string $output): string {
		$output = strtr(mb_scrub($output), array_fill_keys($this->secrets($args), '***'));
		$output = preg_replace('#://[^/\s@]+@#', '://***@', $output); // an address's login
		// A trace quotes the beginning of each argument. Above an error Symfony names its file, and below it the usage.
		$output = preg_replace('/^Stack trace:.*/ms', '', $output);
		$output = array_reverse(preg_split('/^In \S+ line \d+:$/m', $output, 2))[0];
		$lines = preg_grep('/^(In \S+ line \d+:|' . preg_quote($args[0], '/') . '( .*)?|)$/', array_map('trim', explode("\n", $output)), PREG_GREP_INVERT);
		while (count($lines) > 1 && mb_strlen(implode(' ', $lines)) > self::SAID) {
			array_shift($lines);
		}
		return mb_strimwidth(implode(' ', $lines), 0, self::SAID, '…');
	}

	/**
	 * Each line of the secrets a command can say: the values of its options, those AIO gives the container, and those that
	 * Nextcloud itself leaves out of what `occ config:list` shows.
	 *
	 * @return list<string>
	 */
	private function secrets(array $args): array {
		$secrets = [
			...preg_filter('/^--[^=]+=/', '', $args),
			...array_filter(getenv(), fn (string $name): bool => preg_match('/PASS|SECRET|TOKEN|KEY/', $name) === 1, ARRAY_FILTER_USE_KEY),
		];
		$strings = static function (mixed ...$values): array {
			$found = [];
			array_walk_recursive($values, static function (mixed $value) use (&$found): void {
				$found[] = is_string($value) ? $value : '';
			});
			return $found;
		};
		$system = \OCP\Server::get(SystemConfig::class);
		foreach ($system->getKeys() as $key) {
			$secrets = [...$secrets, ...array_diff($strings($system->getValue($key)), $strings($system->getFilteredValue($key)))];
		}
		foreach ($this->appConfig->getApps() as $app) {
			$held = $this->appConfig->getAllValues($app);
			foreach ($this->appConfig->getAllValues($app, filtered: true) as $key => $shown) {
				$secrets = [...$secrets, ...array_diff($strings($held[$key]), $strings($shown))];
			}
		}
		return array_filter(array_map('trim', explode("\n", implode("\n", $secrets))), static fn (string $line): bool => $line !== '');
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

	/** An app of the Safety list: always on for everyone. */
	public function enableApp(string $app): void {
		$enabled = fn () => $this->appConfig->getValueString($app, 'enabled');
		$this->enforce("$app/enabled", $enabled, function () use ($app, $enabled): void {
			if ($enabled() !== 'yes') {
				$this->installApp($app);
			}
		});
	}

	/** What `occ app:enable` does: a shipped app that was never enabled has no installed version until installApp. */
	public function installApp(string $app): void {
		if (!$this->installer->isDownloaded($app)) {
			$this->installer->downloadApp($app);
		}
		$this->installer->installApp($app);
		$this->apps->enableApp($app);
	}

	/** An app that Nextcloud ships on, turned off once: one an administrator turns on later stays on. */
	public function turnOffApp(string $app): void {
		$id = "$app/enabled";
		$current = isset($this->recorded()[$id]) ? $this->appConfig->getValueString($app, 'enabled') : null;
		$this->keep($id, $current, 'no', fn () => $this->apps->disableApp($app));
	}

	/** An app of the Safety list that Nextcloud ships on: always off. */
	public function disableApp(string $app): void {
		$this->enforce("$app/enabled", fn () => $this->appConfig->getValueString($app, 'enabled'), function () use ($app): void {
			if ($this->appEnabled($app)) {
				$this->apps->disableApp($app);
			}
		}, 'yes');
	}
}
