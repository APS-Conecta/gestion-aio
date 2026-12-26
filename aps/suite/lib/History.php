<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\AppFramework\Utility\ITimeFactory;
use OCP\EventDispatcher\IEventDispatcher;
use OCP\IDBConnection;
use OCP\IUserSession;
use OCP\Log\Audit\CriticalActionPerformedEvent;

/** The place's history: every change made in it and every update of the suite and of the store's apps. */
class History {
	private const TABLE = 'aps_suite_history';
	private const SHOWN = 50;

	public function __construct(
		private IDBConnection $db,
		private ITimeFactory $time,
		private IUserSession $session,
		private IEventDispatcher $dispatcher,
	) {
	}

	/**
	 * Records what the person signed in has just done, or the server when nobody is, here and in Nextcloud's audit log.
	 *
	 * @param string $what one sentence in Spanish for an administrator, which holds no password, key or token
	 */
	public function add(string $what): void {
		$insert = $this->db->getQueryBuilder();
		$insert->insert(self::TABLE)->values([
			'at' => $insert->createNamedParameter($this->time->getTime()),
			'who' => $insert->createNamedParameter($this->session->getUser()?->getUID()),
			'what' => $insert->createNamedParameter($what),
		])->executeStatement();
		$this->dispatcher->dispatchTyped(new CriticalActionPerformedEvent('%s', ['what' => $what]));
	}

	/**
	 * The last SHOWN lines, newest first: when, in seconds since 1970, the uid of who, null for the server, and what.
	 *
	 * @return list<array{at: int, who: ?string, what: string}>
	 */
	public function lines(): array {
		$select = $this->db->getQueryBuilder();
		$result = $select->select('at', 'who', 'what')->from(self::TABLE)->orderBy('id', 'DESC')->setMaxResults(self::SHOWN)->executeQuery();
		return array_map(static fn (array $line): array => ['at' => (int)$line['at']] + $line, $result->fetchAll());
	}
}
