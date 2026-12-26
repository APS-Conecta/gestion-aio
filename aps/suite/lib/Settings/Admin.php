<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Settings;

use OCA\ApsSuite\AccountsReview;
use OCP\App\IAppManager;
use OCP\AppFramework\Http\TemplateResponse;
use OCP\AppFramework\Services\IInitialState;
use OCP\IURLGenerator;
use OCP\Settings\IManager;
use OCP\Settings\ISettings;
use OCP\Util;

/** The place's page (src/App.vue). It is no IDelegatedSettings: an administrator cannot hand it to a group. */
class Admin implements ISettings {
	/** The apps it links to and, for the ones whose settings are not in Nextcloud's own, the app's route and section. */
	private const APPS = [
		'ia' => null,
		'estadistica' => null,
		'territorio' => null,
		'recursos_humanos' => ['recursos_humanos.page.index', '#ajustes'],
		'totem' => ['totem.page.admin', ''],
	];

	public function __construct(
		private AccountsReview $review,
		private IAppManager $apps,
		private IInitialState $initialState,
		private IManager $settings,
		private IURLGenerator $url,
	) {
	}

	public function getForm(): TemplateResponse {
		$this->initialState->provideInitialState('review', $this->review->pending());
		$this->initialState->provideInitialState('version', $this->apps->getAppVersion('aps_suite'));
		$this->initialState->provideInitialState('apps', $this->links());
		Util::addScript('aps_suite', 'aps_suite-main');
		return new TemplateResponse('aps_suite', 'admin', renderAs: TemplateResponse::RENDER_AS_BLANK);
	}

	public function getSection(): string {
		return 'aps_suite';
	}

	public function getPriority(): int {
		return 10;
	}

	/** @return list<array{name: string, url: string}> the settings of each app that is on */
	private function links(): array {
		$links = [];
		foreach (self::APPS as $app => $page) {
			if (!$this->apps->isEnabledForUser($app)) {
				continue;
			}
			$section = $this->settings->getSection(IManager::SETTINGS_ADMIN, $app);
			$links[] = [
				'name' => $this->apps->getAppInfo($app)['name'],
				'url' => $section === null
					? $this->url->linkToRoute($page[0]) . $page[1]
					: $this->url->linkToRoute('settings.AdminSettings.index', ['section' => $section->getID()]),
			];
		}
		return $links;
	}
}
