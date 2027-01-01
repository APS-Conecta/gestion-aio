<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCA\ApsSuite\BackgroundJob\SetUpIa;
use OCA\ApsSuite\Migration\Settings;
use OCP\AppFramework\Utility\ITimeFactory;
use OCP\BackgroundJob\IJobList;
use OCP\Http\Client\IClientService;
use OCP\IAppConfig;
use OCP\IGroupManager;
use OCP\Notification\IManager;
use OCP\Notification\INotification;

/**
 * «IA» in Nextcloud: the connector to the engine, the Model it uses and the «IA» contract (CONTEXT.md), from the choice
 * the Provisionador hands over as the answer `ia`: the operator's pick (`model`, written once), the CPUs, the GiB a
 * Model may take in the server's memory (`room`, `room_in_use` for the one in use) and on its graphics card
 * (`gpu_room`), the card's vendor, whether speech runs and the engine keeps the embedding model, the Model that a card
 * new to the server could use (`offer`), and «IA»'s shared destinations. The Model in use stays while the server can
 * run it, also off the Model list; otherwise the preselected one takes its place once it is there and answers. Every
 * run leaves the Model in use loaded, and the engine never lets go of one by itself (community-containers/ollama).
 */
class LocalAi {
	public const CONNECTOR = 'integration_openai';
	/** What follows a Model's tag in the one the suite builds from it with the server's CPUs. */
	private const BUILT = '-aps';
	private const SPEECH = 'http://nextcloud-aio-speech:8000/';
	private const READER = 'http://nextcloud-aio-reader:8000/';
	/** Seconds: a Model's download, its first answer, until nothing can still ask one that was replaced, and until the step runs again when the engine failed. */
	private const DOWNLOAD = 6 * 3600;
	private const ANSWER = 600;
	private const DRAIN = 1200;
	private const RETRY = 600;

	private array $server;

	public function __construct(
		private IAppConfig $config,
		private IClientService $clients,
		private IGroupManager $groups,
		private IManager $notifications,
		private ITimeFactory $time,
		private Aio $aio,
		private IJobList $jobs,
	) {
	}

	/** Whether the engine answers. */
	public function answers(): bool {
		try {
			$this->held();
			return true;
		} catch (\Throwable) {
			return false;
		}
	}

	/**
	 * The «IA» contract's starting lists, each written once: one that exists is the centre's, an empty one too. They come
	 * with the Suite app and not in the choice, which an update at night leaves as the older install handed it over.
	 */
	public function startingLists(): void {
		$folders = json_decode((string)file_get_contents(__DIR__ . '/folders.json'), true, 512, JSON_THROW_ON_ERROR)['fixed'];
		$lists = [
			'ia_groups' => [Intranet::JEFATURAS, 'role-secretario-direccion'],
			// The fixed private unidades' folders, as teams.py's PRIVATE takes them.
			'protected_folders' => array_values(preg_grep('#^Unidades/#', array_keys($folders))),
		];
		foreach ($lists as $key => $value) {
			if (!$this->config->hasKey('ia', $key)) {
				$this->config->setValueArray('ia', $key, $value);
			}
		}
	}

	/** @throws \Throwable when the engine does not answer or a Model does not come: the one in use stays */
	public function setUp(Settings $settings): void {
		$this->server = json_decode($settings->answer('ia', ''), true, 8, JSON_THROW_ON_ERROR);
		$connector = [
			'url' => $this->engine() . 'v1',
			'chat_endpoint_enabled' => '1',
			'request_timeout' => '900',
			'max_tokens' => '1000',
		] + ($this->server['speech'] ? ['stt_url' => self::SPEECH . 'v1', 'default_stt_model_id' => 'parakeet'] : []);
		foreach ($connector as $key => $value) {
			$settings->app(self::CONNECTOR, $key, $value);
		}
		// One an administrator pointed at another service answers nobody from the engine.
		if ($this->connector('url') !== $connector['url']) {
			return;
		}
		$before = $this->connector('default_completion_model_id');
		try {
			$model = $this->serve($this->tag($before), $before);
		} catch (\Throwable $error) {
			$this->again(self::RETRY);
			throw $error;
		}
		if ($model === null) {
			return;
		}
		$this->load($model . self::BUILT);
		$this->offer($model);
		$this->contract($model);
		$this->clean($model);
	}

	/** Loads the Model, with the settings its questions use, before anybody asks: without a prompt it writes nothing. */
	private function load(string $tag): void {
		try {
			$this->ask('POST', 'generate', ['model' => $tag], self::ANSWER);
		} catch (\Throwable) {
			$this->again(self::RETRY);
		}
	}

	/** Has the step run again by itself, in `$seconds`. */
	private function again(int $seconds): void {
		$this->jobs->scheduleAfter(SetUpIa::class, $this->time->getTime() + $seconds);
	}

	/** The tag of the Model in use, `$used`, or of the one that took its place; null when somebody else changed it. */
	private function serve(string $used, string $before): ?string {
		$held = $this->held();
		$pick = $this->server['model'];
		$wanted = $pick ?: $used;
		$model = $wanted !== '' && $this->runs($wanted, $used, $held) ? $wanted : $this->models()[0]['model'];
		if ($used !== '' && $pick === '' && $model !== $used) {
			$this->tell($used, $model, $held);
		}
		$this->fetch($model, $held);
		$this->ask('POST', 'create', ['model' => $model . self::BUILT, 'from' => $model, 'parameters' => ['num_thread' => $this->server['cpus']]]);
		// The size of one just downloaded too.
		$held = $this->held();
		$onCard = !$this->runs($model, $used, $held, card: false);
		if ($model !== $used || $onCard) {
			$this->ask('POST', 'generate', ['model' => $model . self::BUILT, 'prompt' => 'Hola', 'stream' => false, 'options' => ['num_predict' => 1]], self::ANSWER);
		}
		if ($onCard && $model !== $this->models()[0]['model'] && $this->inCard($model) === 0) {
			// Only the card could hold it, and the engine does not use the card.
			if ($model !== $used) {
				$this->delete($model . self::BUILT);
				$this->delete($model);
			}
			$card = $this->server['gpu_room'];
			$this->server = ['model' => '', 'gpu_room' => 0] + $this->server;
			$model = $this->serve($used, $before);
			$this->server['gpu_room'] = $card;
			return $model;
		}
		// A download lasts: what an administrator changed meanwhile stays.
		$this->config->clearCache();
		if ($this->connector('default_completion_model_id') !== $before || $this->connector('url') !== $this->engine() . 'v1') {
			return null;
		}
		if ($model !== $used) {
			$this->config->setValueInt('aps_suite', 'ia_moved', $this->time->getTime());
			$this->config->setValueString(self::CONNECTOR, 'llm_extra_params', $this->extra($this->listed($model)), lazy: true);
		}
		$this->config->setValueString(self::CONNECTOR, 'default_completion_model_id', $model . self::BUILT, lazy: true);
		// The pick is written: from now on the choice is an administrator's, on «IA»'s page.
		$this->config->setValueString('aps_suite', 'ia', json_encode(['model' => ''] + json_decode($this->config->getValueString('aps_suite', 'ia'), true)));
		$this->config->deleteKey('aps_suite', 'ia_told');
		return $model;
	}

	/** The «IA» contract's keys that follow the server at every run, but the backup time when AIO does not say it. */
	private function contract(string $model): void {
		$cargos = array_filter(json_decode((string)file_get_contents(__DIR__ . '/groups.json'), true), fn (array $group): bool => isset($group['category']));
		$held = $this->held();
		$offered = array_filter($this->models(), fn (array $each): bool => $this->runs($each['model'], $model, $held));
		$texts = [
			'engine_url' => $this->engine(),
			'reader_url' => self::READER,
			'preselected_model' => $this->models()[0]['model'],
			'off_list_model' => $this->listed($model) === null ? $model : '',
			'gpu_vendor' => $this->server['gpu_vendor'],
		];
		try {
			$texts['backup_time'] = $this->aio->settings()['daily_backup_time'];
		} catch (\Throwable) {
			// It stays as it was.
		}
		$lists = [
			'models' => array_values(array_map(fn (array $each): array => [
				'model' => $each['model'],
				'name' => $each['name'],
				'download_gb' => $each['download_gb'],
				'settings' => array_filter(['llm_extra_params' => $this->extra($each)]),
			], $offered)),
			'cargos' => array_keys($cargos),
			'escriba_teams' => $this->server['escriba_teams'],
			'escriba_managers' => $this->server['escriba_managers'],
		];
		foreach ($texts as $key => $value) {
			$this->config->setValueString('ia', $key, $value);
		}
		foreach ($lists as $key => $value) {
			$this->config->setValueArray('ia', $key, $value);
		}
		$vectors = array_values(array_filter($this->list(), fn (array $each): bool => isset($each['embedding'])))[0];
		$need = $this->need($model, $held);
		$onCard = $need + $vectors['memory_gib'] <= $this->server['gpu_room'];
		// A Model that the card holds takes none of the server's memory.
		$beside = $vectors['memory_gib'] + ($need <= $this->server['gpu_room'] ? 0 : $need);
		$runs = $this->server['embeddings'] && ($onCard || $beside <= $this->server['room']);
		$this->config->setValueString('ia', 'embeddings_device', $runs && !$onCard ? 'cpu' : '');
		if (!$runs) {
			$this->config->setValueArray('ia', 'embeddings', []);
			return;
		}
		// Last, for the Model answers while this one downloads.
		$this->fetch($vectors['model'], $held);
		$this->config->setValueArray('ia', 'embeddings', ['url' => $this->engine(), 'model' => $vectors['model']]);
	}

	/** Deletes the Models that gave way, known by the one the suite built from each, once nothing can still ask them. */
	private function clean(string $model): void {
		$recent = $this->time->getTime() - $this->config->getValueInt('aps_suite', 'ia_moved') < self::DRAIN;
		$held = $this->held();
		foreach (array_keys($held) as $tag) {
			$old = $this->tag($tag);
			if ($old !== $model && isset($held[$old . self::BUILT])) {
				if ($recent) {
					$this->again(self::DRAIN);
					return;
				}
				$this->delete($tag);
			}
		}
	}

	/** Whether the server can run the Model `$tag`, whose room is larger when it is the one in use. */
	private function runs(string $tag, string $used, array $held, bool $card = true): bool {
		$listed = $this->listed($tag);
		if ($listed === null && !isset($held[$tag])) {
			return false;
		}
		$need = $this->need($tag, $held);
		return (!($listed['gpu_only'] ?? false) && $need <= $this->server[$tag === $used ? 'room_in_use' : 'room'])
			|| ($card && $need <= $this->server['gpu_room']);
	}

	/** The GiB the Model `$tag` needs: the Model list's or, for one off it, its size, which gives the same for the list's. */
	private function need(string $tag, array $held): int {
		return $this->listed($tag)['memory_gib'] ?? (int)ceil($held[$tag]['size'] / 2 ** 30);
	}

	/** The engine holds the Model `$tag`, one of the list's at the digest the release pins. */
	private function fetch(string $tag, array $held): void {
		$pinned = array_column($this->list(), 'digest', 'model')[$tag] ?? $held[$tag]['digest'];
		if (($held[$tag]['digest'] ?? null) === $pinned) {
			return;
		}
		$this->ask('POST', 'pull', ['model' => $tag, 'stream' => false], self::DOWNLOAD);
		// The engine pulls by tag alone, which the registry may have moved since.
		if ($this->held()[$tag]['digest'] !== $pinned) {
			throw new \RuntimeException("El modelo $tag que publica Ollama ya no es el que fija esta versión de APS Conecta Gestión, y «IA» no lo usa");
		}
	}

	/** Tells the administrators, once, that a Model takes the place of the one in use, before its download. */
	private function tell(string $used, string $model, array $held): void {
		if ($this->config->getValueString('aps_suite', 'ia_told') === "$used $model") {
			return;
		}
		['name' => $name, 'download_gb' => $size] = $this->listed($model);
		$why = 'El servidor ya no puede usar el modelo ' . ($this->listed($used)['name'] ?? $used) . ': no tiene la memoria o la tarjeta gráfica que necesita. '
			. "«IA» pasa a usar $name. Si eso cambia, puedes elegir otro modelo en la administración de «IA».";
		if (!isset($held[$model])) {
			$why .= ' Primero debe descargar el modelo nuevo de internet (' . str_replace('.', ',', (string)$size) . ' GB). Hasta entonces «IA» puede responder muy lento o no responder.';
		}
		$notification = $this->notifications->createNotification()->setApp('aps_suite')->setObject('ia', 'model');
		$this->notifications->markProcessed($notification);
		$notification->setSubject('wrong', ['wrong' => '«IA» cambia de modelo', 'remedy' => $why]);
		$this->notify($notification);
		$this->config->setValueString('aps_suite', 'ia_told', "$used $model");
	}

	/**
	 * Tells the administrators, once for each card and Model, that a card new to the server can use a larger Model than
	 * the one in use. The notice leaves with that one (Notifier) or with the card.
	 */
	private function offer(string $model): void {
		$offer = $this->listed($this->server['offer'] ?? '');
		$notification = $this->notifications->createNotification()->setApp('aps_suite')->setObject('ia', 'card');
		if ($offer === null || $offer['memory_gib'] <= $this->need($model, $this->held())) {
			$this->notifications->markProcessed($notification);
			return;
		}
		$told = $this->config->getValueArray('aps_suite', 'ia_offered');
		$new = "{$this->server['gpu_vendor']} {$this->server['gpu_room']} {$offer['model']}";
		// A card that the engine does not use promises nothing.
		if (in_array($new, $told, true) || !$this->inCard($model)) {
			return;
		}
		// The notice of the card before.
		$this->notifications->markProcessed($notification);
		$notification->setSubject('wrong', [
			'wrong' => '«IA» puede usar un modelo mejor',
			'remedy' => "El servidor tiene una tarjeta gráfica que puede usar {$offer['name']}, que responde bien más preguntas. Puedes cambiar el modelo en «Modelo».",
			'used' => $this->connector('default_completion_model_id'),
		]);
		$this->notify($notification);
		$this->config->setValueArray('aps_suite', 'ia_offered', [...$told, $new]);
	}

	/** The bytes of the Model that the engine has on the graphics card; null while it is not loaded. */
	private function inCard(string $model): ?int {
		return array_column($this->ask('GET', 'ps')['models'], 'size_vram', 'name')[$model . self::BUILT] ?? null;
	}

	/** One notification for each administrator. */
	private function notify(INotification $notification): void {
		$notification->setDateTime($this->time->getDateTime());
		foreach ($this->groups->get('admin')->getUsers() as $administrator) {
			$this->notifications->notify((clone $notification)->setUser($administrator->getUID()));
		}
	}

	private function connector(string $key): string {
		return $this->config->getValueString(self::CONNECTOR, $key, lazy: true);
	}

	/** The Model's own tag, of the one the connector or the engine holds. */
	private function tag(string $built): string {
		return preg_replace('/' . self::BUILT . '$/', '', $built);
	}

	/** The connector's setting of the Model's own: its thinking off, which would spend its answer's tokens. */
	private function extra(?array $model): string {
		return $model === null || $model['thinking'] ? '' : '{"reasoning_effort": "none"}';
	}

	private function listed(string $tag): ?array {
		return array_column($this->models(), null, 'model')[$tag] ?? null;
	}

	/** The release's Model list, the preselected one first. */
	private function models(): array {
		return array_values(array_filter($this->list(), fn (array $each): bool => !isset($each['embedding'])));
	}

	private function list(): array {
		return json_decode((string)file_get_contents(__DIR__ . '/model.json'), true, 8, JSON_THROW_ON_ERROR);
	}

	/** @return array<string, array{digest: string, size: int}> the models the engine holds, by tag */
	private function held(): array {
		$held = [];
		foreach ($this->ask('GET', 'tags')['models'] as $model) {
			$held[$model['name']] = ['digest' => 'sha256:' . $model['digest'], 'size' => $model['size']];
		}
		return $held;
	}

	/** Has the engine let go of the Model, which deleting alone leaves loaded, and deletes it. */
	private function delete(string $tag): void {
		try {
			// Without a prompt, `keep_alive` 0 unloads the Model and has it write nothing.
			$this->ask('POST', 'generate', ['model' => $tag, 'keep_alive' => 0]);
		} catch (\Throwable) {
			// The engine may still delete it.
		}
		$this->ask('DELETE', 'delete', ['model' => $tag]);
	}

	private function engine(): string {
		return getenv('APS_IA_ENGINE') ?: 'http://nextcloud-aio-ollama:11434/';
	}

	private function ask(string $method, string $path, array $body = [], int $timeout = 60): array {
		$answer = $this->clients->newClient()->request($method, $this->engine() . "api/$path", [
			'timeout' => $timeout,
			'proxy' => '',
			'nextcloud' => ['allow_local_address' => true],
		] + ($body === [] ? [] : ['json' => $body]));
		return json_decode((string)$answer->getBody(), true) ?? [];
	}
}
