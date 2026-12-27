// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// What every page behind the One-time link does alike: the wizard's (app.js) and the uninstall's (aps/uninstall/www).

export const $ = (id) => document.getElementById(id)

/**
 * Asks the server.
 *
 * @param {string} method The HTTP method.
 * @param {string} path The route, under /api.
 * @param {object} [body] What to send, as JSON.
 */
export async function api(method, path, body) {
	let response
	let answer
	try {
		response = await fetch(path, {
			method,
			headers: body ? { 'Content-Type': 'application/json' } : {},
			body: body ? JSON.stringify(body) : undefined,
		})
		answer = await response.json()
	} catch {
		throw new Error('No se pudo comunicar con el Provisionador. Revisa la conexión e intenta nuevamente.')
	}
	if (!response.ok) {
		throw Object.assign(new Error(answer.error || 'Ocurrió un error inesperado. Intenta nuevamente.'), { answer })
	}
	return answer
}

/**
 * A new element of the page.
 *
 * @param {string} tag Its tag.
 * @param {string} text Its text.
 */
export function element(tag, text) {
	const node = document.createElement(tag)
	node.textContent = text
	return node
}

/** Exchanges the link's secret, the URL fragment that no request line carries, for a session. */
export async function openLink() {
	const code = location.hash.slice(1)
	if (code) {
		history.replaceState(null, '', location.pathname)
		await api('POST', '/api/session', { link: code })
	}
}

/**
 * Fills in the header's motto and the certificate's fingerprint.
 *
 * @param {object} state What GET /api/state answered.
 */
export function showHeader(state) {
	$('motto').textContent = state.motto
	$('fingerprint').querySelector('code').textContent = state.fingerprint
	$('fingerprint').hidden = false
}
