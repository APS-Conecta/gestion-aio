<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite;

use OCP\IGroupManager;
use OCP\IRequest;
use OCP\IURLGenerator;
use OCP\IUserSession;
use OCP\Template\ITemplateManager;
use OCP\Util;
use Psr\Log\LoggerInterface;

/**
 * While the Accounts review is pending, every request but an administrator's ends here, whatever it asks for and however
 * it signs in: Nextcloud loads this app first at each of its ways in (appinfo/info.xml, types).
 */
class Door {
	/** What the login page needs to sign an administrator in, and what signs a staff member out. */
	private const SIGN_IN = ['/login', '/login/webauthn/start', '/login/webauthn/finish', '/csrftoken', '/logout'];
	/** The look of the login and the waiting pages. */
	private const LOOK = '#^/(css|js|apps/theming/(theme|image|icon|img|favicon|manifest))/#';
	/**
	 * An empty document, which Euro-Office's own server fetches for the check that keeps the office on: a check that
	 * failed would leave it off after the review.
	 */
	private const OFFICE_CHECK = '/apps/eurooffice/empty';

	public function __construct(
		private AccountsReview $review,
		private IRequest $request,
		private IUserSession $session,
		private IGroupManager $groups,
		private IURLGenerator $url,
		private ITemplateManager $templates,
		private LoggerInterface $logger,
	) {
	}

	public function guard(): void {
		if (!$this->review->pending()) {
			return;
		}
		try {
			$this->review->remember();
		} catch (\Throwable $e) {
			$this->logger->error('When each account was last used could not be kept.', ['app' => 'aps_suite', 'exception' => $e]);
		}
		try {
			$path = $this->request->getRawPathInfo();
			$page = str_ends_with($this->request->getScriptName(), '/index.php')
				&& (in_array($path, [...self::SIGN_IN, self::OFFICE_CHECK], true) || preg_match(self::LOOK, $path));
			if ($page || $this->administrator()) {
				return;
			}
		} catch (\Throwable) {
			// Nextcloud refused who asks, so the door does too.
		}
		$this->refuse();
	}

	/** Signs in whoever asks, as Nextcloud would right after, with their session, password, app password or token. */
	private function administrator(): bool {
		return ($this->session->isLoggedIn() || \OC::handleLogin($this->request))
			&& $this->session->isLoggedIn()
			&& $this->groups->isAdmin($this->session->getUser()->getUID());
	}

	/** The waiting page, or its answer for a client, which keeps what it has and tries again later. */
	private function refuse(): never {
		http_response_code(503);
		header('Retry-After: 60');
		header('X-Nextcloud-Maintenance-Mode: 1');
		header('Cache-Control: no-store');
		try {
			if (stripos($this->request->getHeader('Accept'), 'html') === false) {
				header('Content-Type: application/json; charset=utf-8');
				echo json_encode(['message' => 'La suite espera que un administrador revise las cuentas.'], JSON_UNESCAPED_UNICODE);
				exit;
			}
			header('Refresh: 60');
			$this->templates->printGuestPage('aps_suite', 'waiting', $this->session->isLoggedIn()
				? ['link' => $this->url->linkToRoute('core.login.logout', ['requesttoken' => Util::callRegister()]), 'label' => 'Entrar con otra cuenta']
				: ['link' => $this->url->linkToRoute('core.login.showLoginForm', [
					'redirect_url' => $this->url->linkToRoute('settings.AdminSettings.index', ['section' => 'aps_suite']),
				]), 'label' => 'Entrar como administrador']);
		} catch (\Throwable $e) {
			$this->logger->error('The waiting page failed.', ['app' => 'aps_suite', 'exception' => $e]);
		}
		exit;
	}
}
