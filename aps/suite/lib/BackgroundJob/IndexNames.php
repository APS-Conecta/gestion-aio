<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\BackgroundJob;

use OCA\ApsSuite\Migration\Settings;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\TimedJob;
use OCP\Http\Client\IClientService;
use OCP\IAppConfig;
use OCP\IConfig;

/**
 * Full-text search finds a document by any word of its name, whatever its capitals. Its app asks in lower case, and its
 * index holds each name whole, as written, through Elasticsearch's analyzer «keyword»: the index's own settings give
 * that analyzer a lower-case filter, and the documents whose names still hold a capital are analysed once more, in
 * place, from the text the index keeps. A pass that is cut goes on with those left.
 */
class IndexNames extends TimedJob {
	public function __construct(
		ITimeFactory $time,
		private IAppConfig $appConfig,
		private IConfig $config,
		private IClientService $clientService,
		private Settings $settings,
	) {
		parent::__construct($time);
		$this->setInterval(60 * 60);
		$this->setTimeSensitivity(self::TIME_INSENSITIVE);
	}

	protected function run($argument): void {
		// Nextcloud holds a job to the night window only from its second run on.
		$night = ((int)gmdate('G') - $this->config->getSystemValueInt('maintenance_window_start', 1) + 24) % 24 < 4;
		if ($night && $this->settings->appEnabled('fulltextsearch')) {
			$this->repair();
		}
	}

	public function repair(): void {
		$this->ask('POST', '_open'); // a run cut after _close left it closed
		if (!isset(current($this->ask('GET', '_settings'))['settings']['index']['analysis']['analyzer']['keyword'])) {
			$this->ask('POST', '_close'); // Elasticsearch takes an analyzer only on a closed index, for under a second
			try {
				$this->ask('PUT', '_settings', ['analysis' => ['analyzer' => ['keyword' => ['type' => 'custom', 'tokenizer' => 'keyword', 'filter' => ['lowercase']]]]]);
			} finally {
				$this->ask('POST', '_open');
			}
		}
		// One document at a time: Elasticsearch refuses a batch of over a tenth of its memory, and one alone was taken before.
		// shortcut: finds the capitals of Latin-1, which hold those of Spanish; list more when names of other alphabets turn up.
		$this->ask('POST', '_update_by_query?conflicts=proceed&refresh=true&scroll_size=1', ['query' => ['regexp' => ['title' => '.*[A-ZÀ-ÖØ-Þ].*']]]);
	}

	private function ask(string $method, string $path, array $body = []): array {
		// The search app's own address of the engine, which holds its login: Nextcloud's client leaves the password out of what it says of a failure.
		$host = $this->appConfig->getValueString('fulltextsearch_elasticsearch', 'elastic_host', lazy: true);
		$index = $this->appConfig->getValueString('fulltextsearch_elasticsearch', 'elastic_index', lazy: true);
		return json_decode((string)$this->clientService->newClient()->request($method, "$host/$index/$path", ($body ? ['json' => $body] : []) + [
			'timeout' => 4 * 60 * 60, 'proxy' => '', 'nextcloud' => ['allow_local_address' => true],
		])->getBody(), true, flags: JSON_THROW_ON_ERROR);
	}
}
