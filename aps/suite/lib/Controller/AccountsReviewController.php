<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCA\ApsSuite\AccountsReview;
use OCA\ApsSuite\History;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCS\OCSBadRequestException;
use OCP\AppFramework\OCS\OCSNotFoundException;
use OCP\AppFramework\OCSController;
use OCP\IDateTimeFormatter;
use OCP\IRequest;

/** The Accounts review after a restore (lib/AccountsReview.php), for an administrator alone. */
class AccountsReviewController extends OCSController {
	public function __construct(
		IRequest $request,
		private AccountsReview $review,
		private History $history,
		private IDateTimeFormatter $dates,
		private ?string $userId,
	) {
		parent::__construct('aps_suite', $request);
	}

	/** The accounts to review, the one unused for longest first. */
	#[ApiRoute(verb: 'GET', url: '/api/v1/accounts-review')]
	public function accounts(): DataResponse {
		$accounts = $this->pending();
		uasort($accounts, static fn (array $a, array $b): int => $a['used'] <=> $b['used']);
		return new DataResponse(array_map(fn (string $uid, array $account): array => [
			'uid' => $uid,
			'name' => $account['user']->getDisplayName(),
			'admin' => $account['admin'],
			'used' => $account['used'] === 0 ? null : $this->dates->formatDate($account['used']),
		], array_map(strval(...), array_keys($accounts)), $accounts));
	}

	/**
	 * Disables the accounts of who has left and then opens the suite to everyone.
	 *
	 * @param list<string> $disable their uids, each one of the accounts to review
	 */
	#[ApiRoute(verb: 'POST', url: '/api/v1/accounts-review')]
	public function confirm(array $disable): DataResponse {
		$accounts = $this->pending();
		$left = [];
		foreach ($disable as $uid) {
			$left[] = $accounts[is_string($uid) ? $uid : '']['user'] ?? throw new OCSBadRequestException('Esa cuenta no está en la revisión.');
		}
		foreach ($left as $user) {
			$user->setEnabled(false);
		}
		$this->review->open();
		// The line goes to the audit log too, which holds no person's name.
		$uids = implode(', ', array_map(static fn ($user): string => $user->getUID(), $left));
		$this->history->add('Revisó las cuentas de la copia restaurada y abrió la suite para todos. '
			. ($left === [] ? 'No desactivó ninguna cuenta.' : "Desactivó: $uids."));
		return new DataResponse();
	}

	private function pending(): array {
		return $this->review->pending()
			? $this->review->accounts((string)$this->userId)
			: throw new OCSNotFoundException('No hay cuentas por revisar.');
	}
}
