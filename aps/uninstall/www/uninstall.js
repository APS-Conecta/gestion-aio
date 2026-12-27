// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The uninstall's page: it exchanges the link's secret for a session and shows the step, whose text is /<step>.html and
// whose code is /<step>.js.
import { $, api, element, openLink, showHeader } from './page.js'

const MINUTE = 60_000 // the page ends once nobody asks for half an hour (aps/uninstall/uninstall.py, IDLE)
const GONE = 'No se pudo comunicar con el servidor: la página se cerró o falló la conexión. No se desinstaló nada. Para '
	+ 'volver, ejecuta de nuevo el comando en el servidor.'
let asking = null

/**
 * The page's last words, in place of the step.
 *
 * @param {string} title The heading.
 * @param {string} text What it says.
 */
function end(title, text) {
	clearInterval(asking)
	$('step').replaceChildren(element('h1', title), element('p', text))
}

/**
 * Says that a request failed; one without an answer means that the page is no longer there.
 *
 * @param {Error} error As `api` throws it.
 */
function failed(error) {
	end('La página no responde', error.answer ? error.message : GONE)
}

/** Closes the page with nothing uninstalled. */
async function leave() {
	try {
		await api('POST', '/api/leave', {})
	} catch (e) {
		return failed(e)
	}
	end('No se desinstaló nada', 'La página se cerró en el servidor y ya puedes cerrar esta ventana. Para volver, ejecuta '
	+ 'de nuevo el comando.')
}

/**
 * Shows a step.
 *
 * @param {string} step Its name, that of its files.
 */
async function show(step) {
	const [text, { default: fill }] = await Promise.all([
		fetch(`/${step}.html`).then((answer) => answer.text()),
		import(`/${step}.js`),
	])
	$('step').innerHTML = text
	fill({ leave, failed })
}

try {
	await openLink()
	showHeader(await api('GET', '/api/state'))
	asking = setInterval(() => api('GET', '/api/state').catch(failed), MINUTE)
	await show('before')
} catch (e) {
	end('Abre el enlace del comando', e.answer ? e.message : GONE)
}
