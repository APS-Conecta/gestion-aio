<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCA\ApsSuite\Migration\Settings;
use OCA\GroupFolders\ACL\Rule;
use OCA\GroupFolders\ACL\RuleManager;
use OCA\GroupFolders\ACL\UserMapping\UserMapping;
use OCA\GroupFolders\Folder\FolderDefinitionWithPermissions;
use OCA\GroupFolders\Folder\FolderManager;
use OCA\GroupFolders\Mount\MountProvider;
use OCP\App\IAppManager;
use OCP\Constants;
use OCP\Files\Cache\ICache;
use OCP\Files\Cache\ICacheEntry;
use OCP\IAppConfig;
use OCP\ITempManager;
use OCP\Server;

/**
 * «Inicio» and the group folder Intranet, where IntraVox keeps its pages. IntraVox's site command writes «Inicio», the
 * other pages and the menu from the facts it gets at every run, and keeps what a person changed in them; the suite
 * writes no page itself. The folder grants every staff member what a team's folder does, and no other group but
 * Nextcloud's administrators, as whom IntraVox reaches it, and those an administrator added, but for IntraVox's own
 * groups. Groupfolders' advanced permissions narrow those grants, and IntraVox follows both: the menu, «Inicio» and the
 * establishment's avisos are the Jefaturas' and the administrators' to edit, and every staff member edits the other pages.
 * Groupfolders' classes are read as they are needed, for a server without that app has none.
 */
class Intranet {
	private const MOUNT = 'Intranet';
	private const STAFF = 'all-staff';
	public const JEFATURAS = 'cat-jefaturas';
	private const ADMINS = 'admin';
	private const GRANTED = [self::STAFF, self::ADMINS];
	/** IntraVox's setup grants them the folder; the suite never uses them, so their grants are nobody's choice. */
	private const INTRAVOX_GROUPS = ['IntraVox Admins', 'IntraVox Editors', 'IntraVox Users'];
	/** The groups the last run gave the folder: an administrator's grants are the others. */
	private const RECORD = 'intranet_granted';
	/** The folder of the pages and the menu, as IntraVox's site command names it. */
	private const ROOT = 'es';
	/** The folder of the avisos, as a member of STAFF sees it in their Files. */
	public const AVISOS = self::MOUNT . '/' . self::ROOT . '/Avisos';
	/** The folders whose content only the Jefaturas and the administrators, who adopt a new «Inicio», change. */
	private const RESTRICTED = [self::ROOT, self::ROOT . '/inicio', self::ROOT . '/Avisos/Establecimiento'];
	/** What the suite's advanced permissions set: to write, create and delete. */
	private const CHANGE = Constants::PERMISSION_UPDATE | Constants::PERMISSION_CREATE | Constants::PERMISSION_DELETE;

	public function __construct(
		private Settings $settings,
		private IAppConfig $appConfig,
		private IAppManager $apps,
		private ITempManager $files,
	) {
	}

	/** Whether setUp has what it needs: the install's last answer, that calendar's link, and both apps. */
	public function ready(): bool {
		return $this->settings->answer('efemerides', '') !== '' && $this->settings->appEnabled('intravox') && $this->settings->appEnabled('groupfolders');
	}

	public function setUp(): void {
		// IntraVox finds its folder by this name alone, so it is set whatever it holds.
		$this->appConfig->setValueString('intravox', 'groupfolder_name', self::MOUNT);
		// As IntraVox's update runs it: the folder and its groups, no pages.
		$this->settings->occ('intravox:setup', '--skip-demo');
		$folders = $this->folders();
		$this->grant($folders[self::MOUNT]);
		$facts = $this->files->getTemporaryFile('.json');
		file_put_contents($facts, json_encode($this->facts($folders), JSON_THROW_ON_ERROR));
		$this->settings->occ('intravox:site', $facts);
		$this->restrict($folders[self::MOUNT]);
	}

	/** Each group folder by its mount point. */
	private function folders(): array {
		return array_column(Server::get(FolderManager::class)->getAllFolders(), null, 'mountPoint');
	}

	/**
	 * Gives the declared groups every permission and takes the folder from IntraVox's own groups and from those the suite
	 * gave it and declares no more. Before the first run here, the install hands over the groups its own step gave
	 * (`intranet_grants`): null from a release that kept no record, whose server holds the install's grants alone.
	 */
	private function grant(object $folder): void {
		$folders = Server::get(FolderManager::class);
		$handed = json_decode($this->settings->answer('intranet_grants', '[]'), true) ?? array_keys($folder->groups);
		$ours = [...self::INTRAVOX_GROUPS, ...$this->appConfig->getValueArray('aps_suite', self::RECORD, $handed)];
		foreach (array_diff(array_intersect(array_keys($folder->groups), $ours), self::GRANTED) as $group) {
			$folders->removeApplicableGroup($folder->id, (string)$group);
		}
		foreach (self::GRANTED as $group) {
			if (!isset($folder->groups[$group])) {
				$folders->addApplicableGroup($folder->id, $group);
			}
			if (($folder->groups[$group]['permissions'] ?? null) !== Constants::PERMISSION_ALL) {
				$folders->setGroupPermissions($folder->id, $group, Constants::PERMISSION_ALL);
			}
		}
		$this->appConfig->setValueArray('aps_suite', self::RECORD, self::GRANTED);
	}

	/**
	 * What IntraVox's site command takes (its lib/Command/SiteCommand.php): the establishment, the declared teams, each by
	 * its group folder's id, which outlives a new name, the apps that are on, the Directorio's groups and the public link
	 * of the calendar «Efemérides Salud».
	 */
	private function facts(array $folders): array {
		return [
			'establishment' => [
				'name' => $this->settings->answer('centre_name', ''),
				'comuna' => $this->settings->answer('centre_comuna', ''),
				'servicio' => $this->settings->answer('centre_health_service', ''),
			],
			'teams' => array_map(static fn (array $team): array => [
				'id' => (string)($folders[$team['folder']]->id ?? throw new \RuntimeException("Falta la carpeta de equipo «{$team['folder']}»")),
				'kind' => $team['kind'] === 'program' ? 'programa' : $team['kind'],
				'name' => $team['name'],
				'jefatura' => $team['jefatura'],
				'folder' => $team['folder'],
			], json_decode($this->settings->answer('teams', '[]'), true)),
			'apps' => $this->apps->getEnabledApps(),
			'directory' => [
				'categories' => ['cat-clinicos', 'cat-tecnicos', 'cat-administrativos', self::JEFATURAS, 'cargo-accounts'],
				'serviceAccounts' => 'service-accounts',
			],
			'efemerides' => $this->settings->answer('efemerides', ''),
		];
	}

	/**
	 * Turns the advanced permissions on and gives the folder those it misses; what an administrator gave any other group
	 * stays, and so does a page they closed to the staff.
	 */
	private function restrict(object $folder): void {
		$folders = Server::get(FolderManager::class);
		$rules = Server::get(RuleManager::class);
		if (!$folder->acl) {
			$folders->setFolderACL($folder->id, true);
		}
		$folder = $folders->getFolder($folder->id); // with its root in the file cache, which the site command filled
		$root = $folder->rootCacheEntry;
		$held = [];
		foreach ($rules->getAllRulesForPrefix($folder->storageId, $root->getPath()) as $path => $given) {
			foreach ($given as $rule) {
				if ($rule->getUserMapping()->getType() === 'group') {
					$held[substr($path, strlen($root->getPath()) + 1)][$rule->getUserMapping()->getId()] = [$rule->getMask(), $rule->getPermissions()];
				}
			}
		}
		$cache = Server::get(MountProvider::class)->getMount(
			FolderDefinitionWithPermissions::fromFolder($folder, $root, Constants::PERMISSION_ALL),
			'/dummy/files/' . $folder->mountPoint, // as Groupfolders' own command opens the folder for no account
		)->getStorage()->getCache();
		foreach ($this->rules($cache, $held) as $path => $wanted) {
			foreach ($wanted as $group => $allowed) {
				if (($held[$path][$group] ?? null) !== [self::CHANGE, $allowed]) {
					$rules->saveRule(new Rule(new UserMapping('group', $group), $cache->getId($path), self::CHANGE, $allowed));
				}
			}
		}
	}

	/**
	 * What each group may change, by path: every staff member each page folder right below ROOT, and only the Jefaturas and
	 * the administrators the RESTRICTED ones. IntraVox's own folders there, which hold no page, stay as ROOT. The pages come
	 * first, so no staff member loses one while ROOT closes.
	 */
	private function rules(ICache $cache, array $held): array {
		$wanted = [];
		foreach ($cache->getFolderContents(self::ROOT) as $entry) {
			$path = self::ROOT . '/' . $entry->getName();
			[$sets, $allows] = $held[$path][self::STAFF] ?? [0, 0];
			if ($entry->getMimeType() === ICacheEntry::DIRECTORY_MIMETYPE
				&& !in_array($entry->getName(), ['images', 'files'], true) && !in_array($entry->getName()[0], ['_', '.'], true)
				&& ($sets & ~$allows & Constants::PERMISSION_READ) === 0) {
				$wanted[$path] = [self::STAFF => self::CHANGE];
			}
		}
		foreach (self::RESTRICTED as $path) {
			$wanted[$path] = [self::STAFF => 0, self::JEFATURAS => self::CHANGE, self::ADMINS => self::CHANGE];
		}
		return $wanted;
	}
}
