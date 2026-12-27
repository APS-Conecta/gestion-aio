<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\Config\IUserConfig;
use OCP\Config\ValueType;
use OCP\IConfig;
use OCP\IGroupManager;
use OCP\IUser;
use OCP\IUserManager;

/**
 * The Accounts review a restored copy waits for. It is pending while the folder the restore leaves in the data folder
 * (aps/images/borgbackup/Dockerfile) holds its mark, which no later copy or restore takes away.
 */
class AccountsReview {
	private const FOLDER = '/aps-accounts-review';
	/** The service accounts, which nobody signs in with (aps/provisionador/teams.py, SERVICE_USERS). */
	private const SERVICE = ['ia-lectura', 'ia-grabaciones', 'efemerides-salud'];

	public function __construct(
		private IConfig $config,
		private IUserConfig $userConfig,
		private IUserManager $users,
		private IGroupManager $groups,
	) {
	}

	public function pending(): bool {
		return file_exists($this->file('pending'));
	}

	/** Keeps when each account was last used in the copy, before a client that tries to enter changes it. */
	public function remember(): void {
		$file = $this->file('last-used.json');
		if (!file_exists($file) && $kept = @fopen($file, 'x')) {
			fwrite($kept, json_encode($this->lastLogins()));
			fclose($kept);
		}
	}

	/** Opens the suite to everyone. */
	public function open(): void {
		if (!unlink($this->file('pending'))) {
			throw new \RuntimeException('The mark of the accounts review could not be removed.');
		}
		@unlink($this->file('last-used.json'));
	}

	/**
	 * The accounts that can sign in, but the reviewer's own, by uid, with when each was last used in the copy, in seconds
	 * since 1970, or 0.
	 *
	 * @return array<string, array{user: IUser, admin: bool, used: int}>
	 */
	public function accounts(string $reviewer): array {
		$used = json_decode((string)@file_get_contents($this->file('last-used.json')), true) ?? $this->lastLogins();
		$accounts = [];
		$this->users->callForAllUsers(function (IUser $user) use (&$accounts, $used, $reviewer): void {
			$uid = $user->getUID();
			if ($user->isEnabled() && !in_array($uid, [$reviewer, ...self::SERVICE], true)) {
				$accounts[$uid] = ['user' => $user, 'admin' => $this->groups->isAdmin($uid), 'used' => $used[$uid] ?? 0];
			}
		});
		return $accounts;
	}

	/** @return array<string, int> */
	private function lastLogins(): array {
		return $this->userConfig->getValuesByUsers('login', 'lastLogin', ValueType::INT);
	}

	private function file(string $name): string {
		return $this->config->getSystemValueString('datadirectory') . self::FOLDER . '/' . $name;
	}
}
