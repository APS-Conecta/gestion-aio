<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCA\ApsSuite\BackgroundJob\UpdateStoreApps;
use OCA\ApsSuite\Migration\Settings;
use OCA\ApsSuite\Migration\Steps;
use OCA\ApsSuite\SetupChecks\Antivirus;
use OCP\App\IAppManager;
use OCP\Http\Client\IClientService;
use OCP\IAppConfig;
use OCP\IURLGenerator;
use Psr\Log\LoggerInterface;

/**
 * What is checked after each night (BackgroundJob\CheckNight). A check answers null when all is well, or `wrong`, what an
 * administrator reads first, and `remedy`, what to do about it; a new one is a function and its line in faults().
 */
class NightCheck {
	private const CSS = '/themes/apsconecta/core/css/server.css';
	private const SUPPORT = ' Si el aviso sigue, contacta a APS Conecta.';
	private const UNREAD = 'No se pudo revisar toda la suite: ';
	/** The apps that are off while their component is not chosen, and that component's container. */
	private const COMPONENTS = [
		'eurooffice' => 'nextcloud-aio-eurooffice',
		'files_fulltextsearch' => 'nextcloud-aio-fulltextsearch',
		'ia' => 'nextcloud-aio-ollama',
	];
	/** What an administrator knows a container by; any other is one of the suite's own services. */
	private const CONTAINERS = [
		'nextcloud-aio-address' => 'la dirección de la suite',
		'nextcloud-aio-clamav' => 'el antivirus',
		'nextcloud-aio-entrance' => 'la puerta de entrada',
		'nextcloud-aio-eurooffice' => 'Euro-Office',
		'nextcloud-aio-fulltextsearch' => 'la búsqueda de archivos por su texto',
		'nextcloud-aio-imaginary' => 'las vistas previas de los archivos',
		'nextcloud-aio-ollama' => '«IA»',
		'nextcloud-aio-places' => 'el buscador de lugares',
		'nextcloud-aio-reader' => 'el lector de documentos de «IA»',
		'nextcloud-aio-reader-parser' => 'el lector de documentos de «IA»',
		'nextcloud-aio-speech' => 'el modelo de voz de «IA»',
		'nextcloud-aio-talk' => 'Talk',
		'nextcloud-aio-talk-recording' => 'el grabador de Talk',
	];

	public function __construct(
		private IAppConfig $appConfig,
		private IAppManager $apps,
		private IClientService $clientService,
		private LoggerInterface $logger,
		private IURLGenerator $url,
		private Settings $settings,
		private TurnedOffApps $turnedOff,
	) {
	}

	/**
	 * Each check by its name. One that breaks is a fault too: it says nothing of the suite's health.
	 *
	 * @param ?array $aio what AIO answers of the night and the containers (Aio::updates), null when it does not
	 * @return array<string, ?array{wrong: string, remedy: string}>
	 */
	public function faults(?array $aio): array {
		return array_map(function (\Closure $check): ?array {
			try {
				return $check();
			} catch (\Throwable $error) {
				$this->logger->error('A check after the night broke.', ['app' => 'aps_suite', 'exception' => $error]);
				return ['wrong' => self::UNREAD . 'una de las revisiones falló.', 'remedy' => 'La suite la repite la próxima noche.' . self::SUPPORT];
			}
		}, [
			'aio' => fn (): ?array => $this->aio($aio),
			'answers' => $this->answers(...),
			'login' => $this->login(...),
			'apps' => fn (): ?array => $this->apps($aio['containers'] ?? []),
			'containers' => fn (): ?array => $aio === null ? null : $this->containers($aio['containers'] ?? null),
			'settings' => $this->settings(...),
			'update' => fn (): ?array => $this->update($aio['night']['update'] ?? null),
		]);
	}

	/** On a server's first check, nobody has noted yet who turned an app off: those that are off are taken as wanted so. */
	public function takeAppsAsTheyAre(): void {
		$this->turnedOff->add(array_values(array_filter(
			array_keys($this->required()),
			fn (string $app): bool => $this->appConfig->getValueString($app, 'enabled') === 'no',
		)));
	}

	private function aio(?array $aio): ?array {
		return $aio !== null ? null : [
			'wrong' => self::UNREAD . 'AIO no responde.',
			'remedy' => 'No se sabe si se descargó la última actualización. Quien administra el servidor puede revisarlo con «sudo aps-conecta».' . self::SUPPORT,
		];
	}

	private function answers(): ?array {
		return $this->nextcloudAnswers() ? null : [
			'wrong' => 'La suite no respondió al revisarla después de la noche.',
			'remedy' => 'Quizás el personal no puede abrirla.' . Antivirus::REMEDY,
		];
	}

	private function nextcloudAnswers(): bool {
		try {
			return json_decode($this->page('/status.php'), true)['maintenance'] === false;
		} catch (\Throwable) {
			return false;
		}
	}

	/** The login page opens, has the suite's theme and does not say «Nextcloud»; the check `answers` tells of one that is down. */
	private function login(): ?array {
		if (!$this->nextcloudAnswers()) {
			return null;
		}
		try {
			$page = $this->page('/index.php/login');
		} catch (\Throwable) {
			return ['wrong' => 'La página de inicio de sesión no se abre.', 'remedy' => ltrim(Antivirus::REMEDY)];
		}
		$wrong = match (true) {
			!$this->hasTheme($page) => 'La página de inicio de sesión no muestra los colores ni la imagen de la suite.',
			str_contains(strip_tags(preg_replace('~<(script|style)\b.*?</\1>~s', '', $page)), 'Nextcloud') => 'La página de inicio de sesión dice «Nextcloud» en vez del nombre de la suite.',
			default => null,
		};
		return $wrong === null ? null : ['wrong' => $wrong, 'remedy' => 'El personal puede entrar igual. La suite vuelve a poner su imagen en su próxima actualización.' . self::SUPPORT];
	}

	private function hasTheme(string $page): bool {
		try {
			return str_contains($page, self::CSS) && $this->page(self::CSS) !== '';
		} catch (\Throwable) {
			return false;
		}
	}

	/** What the suite answers at a path, under its own name and through its front, as staff reach it. */
	private function page(string $path): string {
		return (string)$this->clientService->newClient()->get($this->url->getAbsoluteURL($path), [
			'nextcloud' => ['allow_local_address' => true],
			'proxy' => '',
			'timeout' => 30,
			'verify' => false,
		])->getBody();
	}

	/**
	 * Every app the suite needs is on, but one an administrator turned off, and those of ours are at the version the
	 * release that runs carries. An app of a component goes with its container, whose own check tells of one that is down.
	 */
	private function apps(array $containers): ?array {
		$off = $behind = [];
		foreach ($this->required() as $app => $name) {
			$version = $this->apps->getAppVersion($app, false);
			$ours = str_replace('*', $app, UpdateStoreApps::OURS) . '/appinfo/info.xml';
			if (isset(self::COMPONENTS[$app]) && ($containers[self::COMPONENTS[$app]] ?? false) !== true) {
				continue;
			}
			// Nextcloud answers 0 for an app whose code is not there
			if (!$this->apps->isEnabledForAnyone($app) || $version === '0') {
				in_array($app, $this->turnedOff->ids(), true) || $off[] = "«{$name}» está apagada";
			} elseif (is_file($ours) && [$version, $this->appConfig->getValueString($app, 'installed_version')] !== array_fill(0, 2, $this->apps->getAppInfoByPath($ours)['version'])) {
				$behind[] = "«{$name}» no quedó en la versión que trae la suite";
			}
		}
		return [...$off, ...$behind] === [] ? null : [
			'wrong' => 'Hay aplicaciones que no quedaron bien después de la noche.',
			'remedy' => implode(', ', [...$off, ...$behind]) . '.' . ($off === [] ? '' : ' Activa en «Aplicaciones» la que esté apagada.') . ($behind === [] ? self::SUPPORT : Antivirus::REMEDY),
		];
	}

	/** @return array<string, string> by id, the names of the Default apps and of each other app of ours installed here */
	private function required(): array {
		$required = [];
		$ours = array_map('basename', glob(UpdateStoreApps::OURS));
		foreach (json_decode((string)file_get_contents(__DIR__ . '/pins.json'), true, 512, JSON_THROW_ON_ERROR) as $app) {
			if ((!isset($app['optional']) && !isset($app['ai'])) || $this->appConfig->hasKey($app['id'], 'installed_version')) {
				$required[$app['id']] = $app['name'];
			}
		}
		foreach (array_diff($ours, array_keys($required)) as $app) {
			if ($this->appConfig->hasKey($app, 'installed_version')) {
				$required[$app] = $this->apps->getAppInfo($app, false, 'es')['name'] ?? $app;
			}
		}
		return $required;
	}

	/** @param ?array<string, bool> $containers whether each one AIO would run does */
	private function containers(?array $containers): ?array {
		if ($containers === null) {
			return ['wrong' => self::UNREAD . 'no se sabe si todas sus partes están funcionando.', 'remedy' => 'La suite vuelve a revisarlas la próxima noche.' . self::SUPPORT];
		}
		$down = array_map(
			static fn (string $container): string => self::CONTAINERS[$container] ?? 'un servicio interno de la suite',
			array_keys($containers, false, true),
		);
		return $down === [] ? null : [
			'wrong' => 'Una parte de la suite no está funcionando: ' . implode(', ', array_unique($down)) . '.',
			'remedy' => ltrim(Antivirus::REMEDY),
		];
	}

	private function settings(): ?array {
		$changed = $this->settings->changedSince();
		if ($changed === [] && $this->appConfig->getValueArray('aps_suite', Steps::FAILED) === []) {
			return null;
		}
		$this->logger->warning('The Safety list does not hold: ' . implode(', ', $changed), ['app' => 'aps_suite']);
		return [
			'wrong' => 'Hay ajustes de seguridad u otros de la suite que no quedaron bien.',
			'remedy' => 'La suite vuelve a ponerlos en su próxima actualización. Si el aviso sigue después de ella, contacta a APS Conecta.',
		];
	}

	/** What the night's update left (note_night, Containers/mastercontainer/release-before.sh). */
	private function update(?string $left): ?array {
		$happened = match ($left) {
			'behind' => 'Hay una versión nueva de la suite y el servidor no pudo descargarla.',
			'unread' => 'El servidor no pudo averiguar si hay una versión nueva de la suite.',
			default => null,
		};
		return $happened === null ? null : [
			'wrong' => 'No se pudo descargar la actualización',
			'remedy' => $happened . ' Revisa que tenga internet: vuelve a intentarlo la próxima noche.' . self::SUPPORT,
		];
	}
}
