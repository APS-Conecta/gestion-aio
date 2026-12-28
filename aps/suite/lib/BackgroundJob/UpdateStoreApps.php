<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\BackgroundJob;

use OC\App\AppStore\Fetcher\AppFetcher;
use OC\Installer;
use OCA\ApsSuite\Aio;
use OCA\ApsSuite\History;
use OCA\ApsSuite\Migration\Settings;
use OCP\App\IAppManager;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\Job;
use OCP\IAppConfig;
use Psr\Log\LoggerInterface;

/**
 * The nightly update of the store's apps, those the suite installs and those AIO's components bring; an app of ours
 * moves with the image alone, whatever the store offers under its id. It also installs the Default apps a release added.
 * AIO's night (its backup, the suite's update and its start) makes Nextcloud's container anew and tells it
 * UPDATE_NEXTCLOUD_APPS, and cron starts once that start ended: its first run there is the night's one try. A start by a
 * person tells it nothing, and one with updates paused neither; a pause that came later is read from AIO.
 */
class UpdateStoreApps extends Job {
	/** The sentences of the night's failures, until the next night. */
	public const FAILED = 'store_apps_failed';
	private const TRIED = '/tmp/aps-store-apps-updated'; // goes with the container, which the next night makes anew
	public const OURS = '/usr/src/nextcloud/aps_apps/*'; // the apps the image carries, at the tags aps/pins.json pins

	public function __construct(
		ITimeFactory $time,
		private Aio $aio,
		private IAppConfig $appConfig,
		private IAppManager $apps,
		private History $history,
		private Installer $installer,
		private LoggerInterface $logger,
		private Settings $settings,
		private AppFetcher $store,
	) {
		parent::__construct($time);
	}

	protected function run($argument): void {
		if (getenv('UPDATE_NEXTCLOUD_APPS') !== 'yes' || is_file(self::TRIED)) {
			return;
		}
		$running = fopen(self::TRIED, 'c');
		flock($running, LOCK_EX); // until this run ends, or is cut: over()
		try {
			$paused = $this->aio->settings()['automatic_updates'] !== true;
		} catch (\Throwable) {
			$this->appConfig->setValueArray('aps_suite', self::FAILED, [
				'No se pudo leer la configuración de AIO, así que las aplicaciones de la tienda no se actualizaron.',
			]);
			return;
		}
		$this->appConfig->setValueArray('aps_suite', self::FAILED, $paused ? [] : $this->update());
	}

	/** Whether the store apps are done with for tonight: the job's one try has ended, or this night has none. */
	public static function over(): bool {
		return getenv('UPDATE_NEXTCLOUD_APPS') !== 'yes'
			|| (is_file(self::TRIED) && flock(fopen(self::TRIED, 'r'), LOCK_SH | LOCK_NB));
	}

	/** @return list<string> */
	private function update(): array {
		$ours = ['aps_suite', ...array_map('basename', glob(self::OURS))];
		$theirs = array_diff(array_map('basename', glob(\OC::$SERVERROOT . '/custom_apps/*', GLOB_ONLYDIR)), $ours);
		$behind = array_filter(array_combine($theirs, array_map($this->installer->isUpdateAvailable(...), $theirs)));
		// Nextcloud finds no update of any app both with nothing new and without the store, whose list is then empty.
		$failed = $this->store->get() !== [] ? [] : [
			'La tienda de aplicaciones de Nextcloud no respondió, así que sus aplicaciones no se actualizaron.',
		];
		$updated = [];
		foreach ($behind as $app => $newest) {
			$info = $this->apps->getAppInfo($app, false, 'es');
			if ($this->updated($app)) {
				$updated[] = "«{$info['name']}» se actualizó de la versión {$info['version']} a la versión $newest.";
			} else {
				$failed[] = "«{$info['name']}» no se pudo actualizar y sigue en la versión {$info['version']}.";
			}
		}
		$new = $this->newApps();
		foreach ($new as $app) {
			try {
				$this->settings->installApp($app['id']);
			} catch (\Throwable $error) {
				$failed[] = "«{$app['name']}» no se pudo instalar.";
				$this->logger->error(end($failed), ['app' => 'aps_suite', 'exception' => $error]);
			}
		}
		if ($behind !== [] || $new !== []) {
			exec(PHP_BINARY . ' /browser-texts.php'); // the theme's texts of the apps, over their new ones
		}
		if ($updated !== []) {
			$this->history->add(implode(' ', $updated));
		}
		return $failed;
	}

	/**
	 * The Default apps this server never had, from the pin file its image carries (aps/pins.json); «IA»'s own step
	 * installs it. Nextcloud keeps `enabled` of an app that was turned off or removed.
	 */
	private function newApps(): array {
		return array_filter(
			json_decode((string)file_get_contents(__DIR__ . '/../pins.json'), true, 512, JSON_THROW_ON_ERROR),
			fn (array $app): bool => !isset($app['optional']) && !isset($app['ai']) && !$this->appConfig->hasKey($app['id'], 'enabled'),
		);
	}

	/**
	 * Updates one app with vanilla's own command, whose name in the process list holds AIO's night back while it runs. An
	 * update Nextcloud cannot finish leaves the new code under the old version, which shows everyone the page that asks
	 * for an update: the code before it goes back.
	 */
	private function updated(string $app): bool {
		$code = escapeshellarg(\OC::$SERVERROOT . "/custom_apps/$app");
		$copy = escapeshellarg("/tmp/aps-before-$app");
		exec("rm -rf $copy && cp -a $code $copy", $output, $status);
		if ($status !== 0) {
			return false;
		}
		try {
			$this->settings->occ('app:update', $app);
			return true;
		} catch (\RuntimeException) {
			exec("rm -rf $code && cp -a $copy $code");
			return false;
		} finally {
			exec("rm -rf $copy");
		}
	}
}
