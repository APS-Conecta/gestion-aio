// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later
// The Provisionador's page: it exchanges the link's secret (the URL fragment, never sent in a request
// line) for a session, then drives «Centro», «Dirección», «Equipos», «Almacenamiento», «Revisar» and «Listo» through
// the HTTP API. Before them it asks whether this is a new installation or a copy to restore.
import { $, api, element, openLink, showHeader } from './page.js'

// Leaflet's global: index.html loads leaflet.js before this script.
/* global L */

const CHILE = [-35.7, -71.5]
const STEPS = ['centro', 'direccion', 'equipos', 'almacenamiento', 'revisar', 'listo']
const STATES = { stopped: 'En espera', starting: 'Iniciando', running: 'En ejecución' }
const STEP_STATES = { pending: 'Pendiente', running: 'En curso', green: 'Completado', failed: 'No se completó', waiting: 'En espera' }
const ADMINISTRATOR = 'primer/a administrador/a de la suite'
const APPLY = ' Los cambios se aplican al presionar «Reintentar» en «Revisar».'
const DROPPED = 'Retirado/a: ya no está en la planilla'
const CHOOSE_BACKUP = 'Elige dónde se guarda la copia de seguridad diaria.'
const NO_BACKUP_DISK = 'Ningún disco del servidor tiene espacio suficiente para la copia de seguridad. Libera espacio o '
	+ 'conecta otro disco y vuelve a abrir «Almacenamiento».'
const NO_FILES_DISK = 'Ningún disco del servidor tiene espacio suficiente para los archivos del personal. Libera '
	+ 'espacio o conecta otro disco y vuelve a abrir «Almacenamiento».'
const KEPT_DISK_GONE = 'El disco en que empezó la restauración ya no está en el servidor. Vuelve a conectarlo y presiona '
	+ '«Volver a buscar discos».'
const SAME_DISK = 'La copia de seguridad queda en el mismo disco que los archivos del personal: si ese disco falla, '
	+ 'se pierden ambos. Para protegerlos, conecta otro disco al servidor.'
const AI = 'Instala el motor de IA en este servidor con el modelo que se ajuste a este servidor, el modelo de voz '
	+ 'cuando la memoria lo permite, el conector de Nextcloud y la aplicación «IA», que revisa documentos y escribe '
	+ 'boletines sin enviar datos fuera del servidor. Puedes activarla o desactivarla aquí más adelante.'
let register = null
let selected = null
let map = null
let marker = null
let searching = null
let polling = null
let typing = null
let edits = 0
let installed = false
let looked = null // where the copies listed are and their key, as they were looked for
let restored = false // the wizard restored a copy, which brought the centre and what «Equipos» asks
let following = true // the install's log keeps its newest line in view, unless the operator scrolled up to read

// The screens in order; the navigation opens every one up to the furthest reached. The install's log shows on «Revisar»
// and «Listo» only.
/**
 *
 * @param step
 */
function show(step) {
	clearTimeout(polling)
	if (step !== 'revisar' && step !== 'listo') {
		$('log-panel').hidden = true
	}
	for (const before of ['inicio', 'copias']) { // the first question and its answer, outside the steps
		$(before).hidden = before !== step
	}
	for (const link of document.querySelectorAll('.step-link')) {
		const current = link.dataset.step === step
		$(link.dataset.step).hidden = !current
		if (current) {
			link.parentElement.setAttribute('aria-current', 'step')
		} else {
			link.parentElement.removeAttribute('aria-current')
		}
		if (STEPS.indexOf(link.dataset.step) <= STEPS.indexOf(step)) {
			link.disabled = restored && ['centro', 'equipos'].includes(link.dataset.step)
		}
	}
	if (step === 'centro') {
		map.invalidateSize()
	}
}

/**
 *
 * @param text
 * @param isError
 */
function say(text, isError = false) {
	$('message').textContent = text
	$('message').classList.toggle('error', isError)
}

/**
 *
 * @param message
 */
function locked(message) {
	$('locked-message').textContent = message
	$('locked').hidden = false
}

/**
 *
 */
function fillFilters() {
	const form = $('search')
	for (const r of register.regions) {
		form.region.append(Object.assign(element('option', r.name), { value: r.code }))
	}
	for (const t of register.types) {
		form.type.append(Object.assign(element('option', t.name), { value: t.code }))
	}
	fillComunas()
}

/**
 *
 */
function fillComunas() {
	const form = $('search')
	form.comuna.length = 1
	for (const c of register.comunas) {
		if (!form.region.value || c.region === form.region.value) {
			form.comuna.append(Object.assign(element('option', c.name), { value: c.code }))
		}
	}
}

/**
 *
 */
function search() {
	clearTimeout(searching)
	searching = setTimeout(async () => {
		try {
			showResults(await api('GET', '/api/establishments?' + new URLSearchParams(new FormData($('search')))))
		} catch (e) {
			say(e.message, true)
		}
	}, 200)
}

/**
 *
 * @param code
 */
function typeName(code) {
	return (register.types.find((t) => t.code === code) || { name: code }).name
}

/**
 *
 * @param found
 */
function showResults(found) {
	$('total').textContent = found.total === 0
		? 'Ningún establecimiento coincide con la búsqueda.'
		: found.total > found.rows.length
			? `Se muestran ${found.rows.length} de ${found.total} establecimientos. `
			+ 'Precisa la búsqueda para encontrar el tuyo.'
			: `${found.total} ${found.total === 1 ? 'establecimiento' : 'establecimientos'}.`
	$('results').replaceChildren(...found.rows.map((row) => {
		const button = document.createElement('button')
		button.type = 'button'
		button.dataset.code = row.code
		button.setAttribute('aria-pressed', String(selected?.code === row.code))
		button.append(element('strong', row.name), element('span', `${typeName(row.type)} · ${row.comuna} · ${row.address}`))
		button.addEventListener('click', () => select(row, row.point))
		const item = document.createElement('li')
		item.append(button)
		return item
	}))
}

// `establishment.point` is the register's official point; `point` is where the marker goes.
/**
 *
 * @param establishment
 * @param point
 */
function select(establishment, point) {
	selected = establishment
	place(point)
	map.setView([point.latitude, point.longitude], 16)
	for (const b of $('results').querySelectorAll('button')) {
		b.setAttribute('aria-pressed', String(b.dataset.code === establishment.code))
	}
	$('map-note').textContent = `${establishment.name}. Si el marcador no está sobre el establecimiento, `
		+ 'haz clic en el lugar correcto o arrástralo.'
	$('confirm').disabled = false
	$('reset').disabled = false
	say('')
}

/**
 *
 * @param point
 */
function place(point) {
	const at = [point.latitude, point.longitude]
	if (marker) {
		marker.setLatLng(at)
		return
	}
	const icon = L.divIcon({ className: 'pin', iconSize: [22, 22] })
	marker = L.marker(at, { draggable: true, icon, title: 'Ubicación del establecimiento' }).addTo(map)
}

/**
 *
 * @param centre
 */
function confirmed(centre) {
	say(`Centro confirmado: ${centre.name}, ${centre.comuna}. Zona horaria: ${centre.timezone}.`)
}

/**
 *
 */
async function confirm() {
	const at = marker.getLatLng().wrap()
	const round = (degrees) => Math.round(degrees * 1e6) / 1e6
	try {
		const { centre } = await api('POST', '/api/centre', {
			code: selected.code,
			point: { latitude: round(at.lat), longitude: round(at.lng) },
		})
		confirmed(centre)
		direccion()
	} catch (e) {
		say(e.message, true)
	}
}

// «Dirección»: the centre's name, claimed by itself; a name in use or an outage offers «Reintentar».
/**
 *
 * @param id
 * @param text
 * @param isError
 */
function status(id, text, isError = false) {
	$(id).textContent = text
	$(id).classList.toggle('error', isError)
}

/**
 *
 */
async function direccion() {
	show('direccion')
	$('retry').hidden = true
	$('continue').hidden = true
	try {
		let { address } = await api('GET', '/api/state')
		$('address-name').textContent = address.name
		if (!address.claimed) {
			status('address-status', 'Obteniendo la dirección del servicio de nombres de APS Conecta…');
			({ address } = await api('POST', '/api/address', {}))
		}
		status('address-status', `Dirección asignada: https://${address.name}`)
		$('continue').hidden = false
	} catch (e) {
		status('address-status', e.message, true)
		$('retry').hidden = false
	}
}

// «Equipos»: the sectors, programs and unidades, one per line, and the team each becomes, as the Provisionador
// names it. What is typed is kept as it changes, so «Revisar» shows it; once «Instalar» was pressed the teams stay,
// while a corrected spreadsheet and «Retirar» wait for «Reintentar». The unidades start with the standard five and
// Dirección and Subdirección show as fixed private ones. The planilla is made from the saved teams: its download waits
// for them, also while a change is not saved yet.
/**
 *
 */
async function equipos() {
	try {
		const state = await api('GET', '/api/state')
		installed = Boolean(state.install)
		for (const [kind, list] of [['sector', 'sectors'], ['program', 'programs'], ['unidad', 'unidades']]) {
			$(list).value = state.teams.filter((team) => team.kind === kind).map((team) => team.name).join('\n')
			$(list).disabled = installed
		}
		$('teams-save').disabled = installed
		$('people-template').disabled = !state.teams_saved
		showTeams(state)
		showPeople(state)
	} catch (e) {
		status('teams-status', e.message, true)
	}
	show('equipos')
}

// The fixed private unidades, which «Equipos» always shows but never takes as typed.
const FIXED_UNITS = ['Dirección', 'Subdirección']

/**
 *
 * @param root0
 * @param root0.teams
 */
function showTeams({ teams: declared }) {
	$('teams').replaceChildren(
		...declared.map((team) => item(team.name, '', `Carpeta ${team.folder}`)),
		...FIXED_UNITS.map((unit) => item(unit, 'fixed', 'Unidad fija y privada del equipo directivo')),
	)
}

/**
 *
 */
async function keepTeams() {
	clearTimeout(typing)
	if ($('sectors').disabled) {
		return true
	}
	const saving = edits
	try {
		const plan = await api('POST', '/api/teams', {
			sectors: $('sectors').value.split('\n'),
			programs: $('programs').value.split('\n'),
			unidades: $('unidades').value.split('\n'),
		})
		showTeams(plan)
		showPeople(plan)
		if (saving === edits) {
			status('teams-status', 'Los equipos quedaron guardados.')
			$('people-template').disabled = false
		}
		return true
	} catch (e) {
		status('teams-status', e.message, true)
		return false
	}
}

// The people the uploaded spreadsheet loads, each with their cargo and the box «Retirar» takes, or each of its errors
// by line. The first administrator is not retired; a person a corrected spreadsheet drops once the install made their
// account is.
/**
 *
 * @param root0
 * @param root0.groups
 * @param root0.people
 * @param root0.errors
 * @param root0.retired
 * @param root0.dropped
 */
function showPeople({ groups, people, errors, retired, dropped }) {
	$('people-errors').replaceChildren(...errors.map((error) => element('li', error)))
	$('people').replaceChildren(...people.map((person) => {
		const gone = retired.includes(person.user)
		const box = Object.assign(document.createElement('input'), { type: 'checkbox', value: person.user, checked: gone, disabled: gone || person.admin })
		const label = element('label', '')
		label.append(box, element('strong', person.name))
		const node = element('li', '')
		node.dataset.state = gone ? 'retired' : ''
		node.append(label, element('span', [gone && 'Retirado/a', person.user, person.email, groups[person.cargo], person.admin && ADMINISTRATOR].filter(Boolean).join(' · ')))
		return node
	}), ...dropped.map((person) => item(person.name, 'retired', `${DROPPED} · ${person.user}`)))
	$('retire').disabled = true
	$('retire-confirm').hidden = true
}

/**
 *
 */
function ticked() {
	return [...$('people').querySelectorAll('input:checked:enabled')]
}

// «Retirar» asks first: the ticked people's accounts are disabled and leave every group the install manages, keeping
// their files and shares.
/**
 *
 */
function askRetire() {
	$('retire-question').textContent = `¿Retirar a ${ticked().map((box) => box.parentElement.textContent).join(', ')}? `
		+ 'Su cuenta se desactivará y saldrá de todos los grupos que asigna la instalación; sus archivos y lo que '
		+ 'compartió se conservan, y podrá reactivarse en «Cuentas», en APS Conecta Gestión.'
	$('retire-confirm').hidden = false
}

/**
 *
 */
async function retire() {
	const users = ticked().map((box) => box.value)
	try {
		showPeople(await api('POST', '/api/retire', { users }))
		status('people-status', `Se retiró a ${users.length} ${users.length === 1 ? 'persona' : 'personas'}.`
		+ (installed ? APPLY : ''))
	} catch (e) {
		status('people-status', e.message, true)
	}
}

// The people workbook, built for the centre: the Provisionador sends its bytes in base64.
/**
 *
 */
async function template() {
	try {
		const { file, content } = await api('GET', '/api/spreadsheet')
		const bytes = Uint8Array.from(atob(content), (char) => char.charCodeAt(0))
		const link = Object.assign(document.createElement('a'), { download: file, href: URL.createObjectURL(new Blob([bytes], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' })) })
		link.click()
	} catch (e) {
		status('people-status', e.message, true)
	}
}

// The spreadsheet's bytes as the operator saved it, in base64: the Provisionador reads them.
/**
 *
 */
async function upload() {
	const file = $('people-file').files[0]
	if (!file) {
		return
	}
	const bytes = new Uint8Array(await file.arrayBuffer())
	$('people-file').value = ''
	try {
		const plan = await api(
			'POST',
			'/api/people',
			{ file: file.name, content: btoa(Array.from(bytes, (byte) => String.fromCharCode(byte)).join('')) },
		)
		showPeople(plan)
		status(
			'people-status',
			plan.errors.length
				? 'La planilla tiene errores: corrígelos y súbela de nuevo.'
				: `Se cargó la planilla: ${plan.people.length} ${plan.people.length === 1 ? 'persona' : 'personas'}.`
					+ (installed ? APPLY : ''),
			plan.errors.length > 0,
		)
	} catch (e) {
		status('people-status', e.message, true)
	}
}

// Whether this browser opens the suite at its name.
/**
 *
 * @param name
 */
async function opens(name) {
	try {
		await fetch(`https://${name}/status.php`, { mode: 'no-cors', cache: 'no-store', signal: AbortSignal.timeout(8000) })
		return true
	} catch {
		return false
	}
}

// On «Listo», where the suite answers at its name: asked again every 15 seconds, the wizard closed or not, as the
// operator may change the router meanwhile.
/**
 *
 * @param name
 */
async function reach(name) {
	if (await opens(name)) {
		status('reach', `Este equipo abre https://${name} correctamente.`)
	} else {
		status('reach', `Este equipo no logra abrir https://${name}, aunque la suite ya responde en el servidor: `
		+ 'el DNS de esta red descarta las respuestas que apuntan a direcciones internas. En el router, permite esas '
		+ `respuestas para ${name.split('.').slice(1).join('.')} (una excepción a la protección contra «DNS `
		+ 'rebinding») y vuelve a conectar este equipo a la red. Esta página lo comprobará de nuevo por sí sola.', true)
	}
	polling = setTimeout(() => reach(name), 15000)
}

// «Almacenamiento»: every disk of the server, as GET /api/storage reads it now, with what it may hold or why it can't,
// where the staff's files go and, once chosen, the nightly backup; the backup folder on the system disk stands for that
// disk.
/**
 *
 */
async function almacenamiento() {
	show('almacenamiento')
	$('storage-warning').before($('storage-ssh'))
	$('ssh-check').hidden = false
	try {
		showStorage(await api('GET', '/api/storage'))
	} catch (e) {
		status('storage-status', e.message, true)
	}
}

// Both parts are choices: the files disk until «Instalar» was pressed, the backup destination until «Listo».
// «Continuar» waits for both, and the page says why one cannot be chosen.
/**
 *
 * @param storage
 */
function showStorage(storage) {
	const system = storage.disks.find((disk) => disk.system)
	$('storage-files').replaceChildren(...storage.disks.map((disk) => placeRow(
		'files',
		disk.id,
		diskName(disk),
		disk,
		storage.files === disk.id,
		storage.files_locked,
	)))
	$('storage-backups').replaceChildren(
		placeRow('backups', 'folder', folderName(storage), system, Boolean(storage.backups?.folder)),
		...storage.disks.filter((disk) => !disk.system).map((disk) => placeRow(
			'backups',
			disk.id,
			diskName(disk),
			disk,
			storage.backups?.disk === disk.id,
		)),
		placeRow('backups', 'ssh', 'Otro computador (SSH)', null, Boolean(storage.backups?.ssh)),
	)
	const ssh = storage.backups?.ssh
	if (ssh) {
		for (const field of ['host', 'port', 'user', 'folder']) {
			$(`ssh-${field}`).value = ssh[field]
		}
		showKey(storage.ssh_key)
	}
	$('storage-ssh').hidden = !ssh && !$('storage-ssh').dataset.open
	$('storage-warning').textContent = SAME_DISK
	$('storage-warning').hidden = !storage.same_disk
	$('storage-continue').disabled = !(storage.files && storage.backups)
	const anywhere = storage.disks.some((disk) => disk.backups)
	status('storage-status', !storage.files
		? NO_FILES_DISK
		: storage.backups
			? ''
			: anywhere
				? CHOOSE_BACKUP
				: NO_BACKUP_DISK, !storage.files || !anywhere)
}

// A row of one part: a disk or the backup folder, with the radio button that chooses it, «Se usará» where the part goes,
// else whether it may hold it, its size and free space and, where it may not, why.
/**
 *
 * @param part
 * @param value
 * @param name
 * @param disk
 * @param chosen
 * @param locked
 */
function placeRow(part, value, name, disk, chosen, locked = false) {
	const reason = disk?.reasons[part]
	const radio = Object.assign(document.createElement('input'), { type: 'radio', name: part, value, checked: chosen, disabled: Boolean(reason) || locked })
	const label = element('label', '')
	label.append(radio, element('strong', name))
	const node = element('li', '')
	node.dataset.id = value
	node.dataset.state = chosen ? 'chosen' : reason ? 'refused' : ''
	node.append(label, element('span', chosen ? 'Se usará' : reason ? 'No disponible' : 'Disponible'))
	const facts = disk
		? [gigabytes(disk.size), disk.free === null ? null : `${gigabytes(disk.free)} libres`, reason]
		: ['Por SSH, a un computador del establecimiento o a un servicio de copias con Borg']
	node.append(element('p', facts.filter(Boolean).join(' · ')))
	return node
}

/**
 *
 * @param event
 */
async function choosePlace(event) {
	const { name, value } = event.target
	if (value === 'ssh') { // the other computer is chosen once its test passes («Probar la conexión»)
		$('storage-ssh').dataset.open = 'yes'
		$('storage-ssh').hidden = false
		return
	}
	if (name === 'backups') {
		delete $('storage-ssh').dataset.open
	}
	const body = name === 'files' ? { files: value } : { backups: value === 'folder' ? { folder: true } : { disk: value } }
	try {
		showStorage(await api('POST', '/api/storage', body))
	} catch (e) {
		showStorage(await api('GET', '/api/storage'))
		status('storage-status', e.message, true)
	}
}

// The other computer, as «Almacenamiento» and «Restaurar una copia» ask for it with the same fields.
/**
 *
 */
function remote() {
	return { host: $('ssh-host').value.trim(), port: Number($('ssh-port').value), user: $('ssh-user').value.trim(), folder: $('ssh-folder').value.trim() }
}

// The other computer: AIO's key made and shown, the computer tested at once; a refusal says why, with the key to add.
/**
 *
 */
async function testRemote() {
	const ssh = remote()
	status('ssh-status', 'Probando el otro computador…')
	try {
		showStorage(await api('POST', '/api/storage', { backups: { ssh } }))
		status('ssh-status', 'El otro computador responde: la copia de seguridad diaria irá allí.')
	} catch (e) {
		if (e.answer?.key) {
			showKey(e.answer.key)
		}
		status('ssh-status', e.message, true)
	}
	$('ssh-test').textContent = 'Probar de nuevo'
}

/**
 *
 * @param key
 */
function showKey(key) {
	$('ssh-key').textContent = key || ''
	$('ssh-key-note').hidden = !key
}

// Where the nightly backup goes, as «Revisar» and «Listo» say it, with the warning when it shares the files disk.
/**
 *
 * @param storage
 */
function backupPlace(storage) {
	const byId = (id) => storage.disks.find((disk) => disk.id === id)
	const ssh = storage.backups?.ssh
	const place = !storage.backups
		? 'Aún sin elegir: se elige en «Almacenamiento».'
		: storage.backups.folder
			? `Cada día, en la carpeta ${storage.folder} del servidor.`
			: ssh
				? `Cada día, en el otro computador ${ssh.host}, carpeta ${ssh.folder} del usuario ${ssh.user}.`
				: `Cada día, en el disco ${diskName(byId(storage.backups.disk))}.`
	return storage.same_disk ? `${place} ${SAME_DISK}` : place
}

/**
 *
 * @param bytes
 */
function gigabytes(bytes) {
	return `${Math.round(bytes / 1e9).toLocaleString('es-CL')} GB`
}

/**
 *
 * @param disk
 */
function diskName(disk) {
	if (disk.system) {
		return 'Disco del sistema'
	}
	return `${disk.model || 'Disco'} (${disk.device}${disk.usb ? ', USB' : ''})`
}

/**
 *
 * @param storage
 */
function folderName(storage) {
	return `Carpeta de copias de este servidor, ${storage.folder}`
}

// «Restaurar una copia»: where the recovery sheet says the copies are, a disk, a folder or another computer, and their
// key, sent in a request's body alone. Another computer is asked for with the fields of «Almacenamiento», and the search
// for copies is its test: a refusal says why, with the key to add. The copies found are listed newest first, with the
// establishment they are of; what the copies say reaches the page as text. The one picked is restored on the disk picked
// for the files, once the operator accepts what is lost and says the old server is off; a restore that was cut says why and is asked again, on the disk it began to write.
/**
 *
 */
async function copias() {
	show('copias')
	$('copies-key-field').before($('storage-ssh'))
	$('ssh-check').hidden = true
	copiesPlace()
	if (!$('copies-look').disabled) { // unless copies are being opened
		status('copies-status', '')
	}
	try {
		const { kept: onServer, disks, folder, files } = await api('GET', '/api/copies')
		$('copies-kept').replaceChildren(...onServer.map(keptRow))
		$('copies-disks').replaceChildren(...disks.map((disk) => placeRow('copies', disk.id, diskName(disk), disk, false)))
		copiesPlace()
		if (document.activeElement !== $('copies-folder')) { // it would join the path being typed
			$('copies-folder').value ||= folder
		}
		const { restore } = await api('GET', '/api/state')
		const kept = restore?.files
		$('copies-back').hidden = Boolean(kept)
		$('restore-files').replaceChildren(...files.map((disk) => placeRow('files', disk.id, diskName(disk), disk, disk.id === kept, Boolean(kept))))
		if (restore) {
			followRestore(restore, true)
		}
	} catch (e) {
		status('copies-status', e.message, true)
	}
}

// What an uninstall kept on this server, with the centre and the date; its key is beside it, so nobody types one.
/**
 *
 * @param kept
 */
function keptRow(kept) {
	const node = placeRow('copies', kept.folder, `Conservadas al desinstalar: ${kept.of}`, null, false)
	node.querySelector('p').textContent = `${kept.folder} · No necesitas escribir la clave: está junto a las copias.`
	return node
}

// The place picked for the copies, with the fields it asks for shown.
/**
 *
 */
function copiesPlace() {
	const chosen = $('copies').querySelector('input[name=copies]:checked')?.value
	$('copies-folder-field').hidden = chosen !== 'folder'
	$('storage-ssh').hidden = chosen !== 'ssh'
	$('copies-key-field').hidden = keptChosen()
	return chosen
}

/**
 *
 */
function keptChosen() {
	return Boolean($('copies-kept').querySelector('input:checked'))
}

/**
 *
 * @param event
 */
async function lookForCopies(event) {
	event.preventDefault()
	const chosen = copiesPlace()
	const place = keptChosen()
		? { kept: chosen }
		: chosen === 'folder'
			? { folder: $('copies-folder').value.trim() }
			: chosen === 'ssh' ? { ssh: remote() } : { disk: chosen }
	looked = { place, key: place.kept ? '' : $('copies-key').value }
	$('copies-look').disabled = true
	$('copies-found').hidden = true
	status('copies-status', 'Abriendo las copias… La primera vez puede tardar varios minutos.')
	try {
		showCopies(await api('POST', '/api/copies', looked))
		showKey(null)
	} catch (e) {
		showKey(e.answer?.key)
		status('copies-status', e.message, true)
	}
	$('copies-look').disabled = false
}

/**
 *
 * @param found
 */
function showCopies(found) {
	const { copies, centre, address } = found
	status('copies-status', copies.length === 1 ? 'Se encontró 1 copia.' : `Se encontraron ${copies.length} copias.`)
	$('copies-of').textContent = centre
		? `Son de ${centre.name} (${centre.comuna}, ${centre.region}), con la dirección https://${address}.`
		: `Son de la instalación con la dirección https://${address}.`
	$('copies-list').replaceChildren(...copies.map((copy) => {
		const node = item(moment(copy.time), '', copy.size === null ? 'Tamaño desconocido' : copySize(copy.size))
		const radio = Object.assign(document.createElement('input'), { type: 'radio', name: 'copy', value: copy.archive })
		radio.addEventListener('change', () => pick(copy))
		const label = element('label', '')
		label.append(radio, node.querySelector('strong'))
		node.prepend(label)
		return node
	}))
	$('restore-copy').hidden = true
	$('copies-found').hidden = false
}

/**
 *
 * @param time
 */
function moment(time) {
	return new Date(time).toLocaleString('es-CL', { dateStyle: 'full', timeStyle: 'short' })
}

/**
 *
 * @param bytes
 */
function copySize(bytes) {
	return bytes < 1e9 ? `${Math.ceil(bytes / 1e6)} MB` : gigabytes(bytes)
}

// The date picked: what is lost with it and, on another computer, how much AIO's two readings of the copy may download.
/**
 *
 * @param copy
 */
function pick(copy) {
	const [size, twice] = copy.size === null ? ['', ''] : [` y ocupa ${copySize(copy.size)}`, ` hasta ${copySize(2 * copy.size)},`]
	$('restore-download').hidden = !looked.place.ssh
	$('restore-download').textContent = `Esta copia está en otro computador${size}. Al restaurarla se puede descargar completa dos veces,${twice} `
		+ 'y eso puede tardar horas. Deja encendidos este servidor y el otro computador.'
	$('restore-loses').textContent = `Entiendo que se pierde todo lo guardado después del ${moment(copy.time)}: archivos, cuentas y datos de las aplicaciones.`
	$('restore-kept').hidden = !looked.place.kept
	$('old-server').hidden = Boolean(looked.place.kept) // the suite of this server, which is gone
	$('restore-lost').checked = false
	status('restore-status', '')
	$('restore-copy').hidden = false
}

/**
 *
 * @param event
 */
async function restoreCopy(event) {
	event.preventDefault()
	$('restore-start').disabled = true
	status('restore-status', 'Revisando la copia y el disco…')
	try {
		const { restore } = await api('POST', '/api/restore', {
			...looked,
			archive: $('copies-list').querySelector('input:checked')?.value,
			files: $('restore-files').querySelector('input:checked')?.value,
			lost: $('restore-lost').checked,
			old_server_off: $('old-server-off').checked,
		})
		status('restore-status', '')
		followRestore(restore)
	} catch (e) {
		showKey(e.answer?.key)
		status('restore-status', e.message, true)
	}
	$('restore-start').disabled = false
}

/**
 *
 * @param restore the restore, as GET /api/state answers it
 * @param listed whether the disks were listed for this answer
 */
function followRestore(restore, listed = false) {
	const running = restore.status === 'running'
	$('copies').hidden = running
	if (running) {
		$('copies-found').hidden = true
		status('copies-status', `Restaurando la copia del ${moment(restore.time)}: puede tardar horas, según su tamaño. Deja el `
		+ 'servidor encendido y el disco o el computador de las copias conectado; esta página avanza por sí sola.')
		clearTimeout(polling)
		polling = setTimeout(() => api('GET', '/api/state').then((state) => followRestore(state.restore), () => followRestore(restore)), 3000)
	} else if (restore.status === 'done') {
		restored = true
		direccion()
	} else {
		if (restore.files && !listed) {
			return copias()
		} // the disk it began to write is the one it is repeated on
		const gone = restore.files && !$('restore-files').querySelector('input:checked')
		status('copies-status', gone ? `${restore.reason} ${KEPT_DISK_GONE}` : restore.reason, true)
	}
}

// «Revisar»: one summary of what will be installed, then «Instalar»; the progress follows each step and, once AIO runs
// our components, each container as AIO reports it, until «Listo».
/**
 *
 */
async function revisar() {
	show('revisar')
	try {
		const state = await api('GET', '/api/state')
		const { centre, address } = state
		$('summary-centre').textContent = `${centre.name} (${centre.comuna}, ${centre.region})`
		$('summary-address').textContent = `https://${address.name}`
		$('summary-copy').textContent = restored
			? `La del ${moment(state.restore.time)}, con sus archivos, equipos, personas, cuentas y aplicaciones. ${state.restore.notice || ''}`
			: ''
		$('summary-teams').replaceChildren(...(state.teams.length
			? state.teams.map((team) => element('li', team.name))
			: [element('li', 'Sin sectores, programas ni unidades')]))
		$('summary-people').replaceChildren(...(state.people.length
			? state.people.map((person) => element('li', `${person.name} (${person.user})${person.admin ? `, ${ADMINISTRATOR}` : ''}`
			+ (state.retired.includes(person.user) ? ', retirado/a' : '')))
			: [element('li', state.errors.length
					? 'La planilla del personal tiene errores: corrígela en «Equipos»'
					: 'Sin planilla del personal')]))
		$('summary-people').append(...state.dropped.map((person) => element('li', `${person.name} (${person.user}), ${DROPPED.toLowerCase()}`)))
		$('summary-cargo').replaceChildren(...state.cargo_accounts.map((account) => element('li', `${account.name} (${account.user})`)))
		$('summary-groups').replaceChildren(...Object.entries(state.groups).filter(([id]) => id.startsWith('team-')).map(([id, name]) => {
			const members = 1 + state.people.filter((person) => person.team === id && !state.retired.includes(person.user)).length // the jefatura too
			return element('li', `${name}: ${members} ${members === 1 ? 'integrante' : 'integrantes'}`)
		}))
		$('summary-components').replaceChildren(...state.components.map((name) => element('li', name)))
		$('summary-apps').replaceChildren(...state.apps.map((name) => element('li', name)))
		$('optional-apps').replaceChildren(...state.optional_apps.map(choice))
		const ai = choice({ id: 'ai', name: 'IA', summary: `${AI} ${state.ai.gpu}`, chosen: state.ai.chosen })
		if (state.ai.models?.length) {
			ai.append(modelList(state.ai.models))
		} // the Models the fit rule allows, each with its download size, and the one in use, marked
		if (state.ai.reason) {
			ai.append(element('p', state.ai.reason))
		} // the server does not reach «IA»'s minimum, and the row cannot be turned on
		if (state.ai.speech) {
			ai.append(element('p', state.ai.speech.reason))
		} // whether the Speech model will run, and why, before «Instalar»
		if (state.ai.card) {
			ai.append(cardOffer(state.ai.card))
		} // what an NVIDIA card lacks, before «Instalar»
		$('ai').replaceChildren(ai)
		follow(state, false)
		const storage = await api('GET', '/api/storage')
		const files = storage.disks.find((disk) => disk.id === storage.files)
		$('summary-files').textContent = files ? diskName(files) : NO_FILES_DISK
		$('summary-backups').textContent = backupPlace(storage)
	} catch (e) {
		status('install-status', e.message, true)
	}
}

// An optional app, off unless the operator ticked it; the choice of the first «Instalar» stays.
/**
 *
 * @param app
 */
function choice(app) {
	const box = Object.assign(document.createElement('input'), { type: 'checkbox', value: app.id, checked: app.chosen })
	const label = element('label', '')
	label.append(box, element('strong', app.name), element('span', app.summary))
	const node = element('li', '')
	node.append(label)
	return node
}

// What the server's NVIDIA card lacks, and the button that installs it; whoever does not press it changes nothing.
/**
 *
 * @param card
 */
function cardOffer(card) {
	const node = element('div', '')
	node.id = 'card'
	node.setAttribute('role', 'status')
	node.append(element('p', card.text))
	if (card.offer) {
		const button = Object.assign(element('button', 'Instalar lo que falta'), { type: 'button' })
		button.addEventListener('click', async () => {
			button.disabled = true
			try {
				await api('POST', '/api/nvidia', {})
				await revisar()
			} catch (e) {
				button.disabled = false
				status('install-status', e.message, true)
			}
		})
		node.append(button)
	}
	return node
}

// The page follows the card's installation until it ends, and then draws «IA» again: its Models may have changed.
/**
 *
 */
function followCard() {
	clearTimeout(polling)
	polling = setTimeout(async () => {
		const state = await api('GET', '/api/state').catch(() => null)
		if ($('revisar').hidden) {
			return
		} // the person went to another step
		if (state && state.ai.card?.status !== 'installing') {
			revisar()
		} else {
			followCard()
		}
	}, 3000)
}

// «IA»'s Models: the ones the fit rule allows this server, each with its download size and, on a server with a graphics
// card, the note that it is untested on one (E2B has none, nor E4B on NVIDIA's), the picked one's radio
// checked — the Model in use, which also has a row when it is none of those, or before «Instalar» the operator's pick, a
// restored copy's or the preselected one — and choosing another one changes it.
/**
 *
 * @param offered
 */
function modelList(offered) {
	const node = element('ul', '')
	node.className = 'choices'
	node.setAttribute('aria-label', 'Elige el modelo que «IA» instalará')
	for (const model of offered) {
		const radio = Object.assign(document.createElement('input'), { type: 'radio', name: 'ai-model', value: model.model, checked: model.picked })
		const label = element('label', '')
		const size = model.download_gb ? `${model.download_gb.toFixed(1).replace('.', ',')} GB` : 'modelo actual'
		label.append(radio, element('strong', model.name), element('span', model.note ? `${size} · ${model.note}` : size))
		const row = element('li', '')
		row.append(label)
		node.append(row)
	}
	return node
}

/**
 *
 * @param name
 * @param state
 * @param label
 * @param reason
 */
function item(name, state, label, reason) {
	const node = element('li', '')
	node.dataset.state = state
	node.append(element('strong', name), element('span', label))
	if (reason) {
		node.append(element('p', reason))
	}
	return node
}

// The install's log, newest at the bottom, each line at this computer's time.
/**
 *
 * @param lines
 */
function showLog(lines) {
	$('log').replaceChildren(...lines.map((line) => {
		const node = element('li', ` ${line.text}`)
		node.prepend(Object.assign(element('time', new Date(line.time).toLocaleTimeString('es-CL', { hourCycle: 'h23' })), { dateTime: line.time }))
		return node
	}))
	if (following) {
		$('log').scrollTop = $('log').scrollHeight
	}
}

// `jump`: at «Listo», go on to its screen (not when the operator came back to «Revisar»). A failed or waiting step is
// red, with its reason; «Reintentar» runs those again. The install's log follows, there and on «Listo».
/**
 *
 * @param state
 * @param jump
 */
function follow(state, jump = true) {
	const install = state.install
	if (jump && install?.status === 'failed') {
		return revisar()
	} // the run may have changed the Model in use: draw the marks again
	$('log-panel').hidden = !install
	showLog(install?.log || [])
	$('install').hidden = Boolean(install) && install.status !== 'failed'
	$('install').textContent = install?.status === 'failed' ? 'Reintentar' : 'Instalar'
	for (const [part, hidden] of [['new', restored], ['restored', !restored]]) {
		for (const node of document.querySelectorAll(`[data-${part}]`)) {
			node.hidden = hidden
		}
	}
	for (const box of $('optional-apps').querySelectorAll('input')) {
		box.disabled = Boolean(install)
	}
	for (const box of $('ai').querySelectorAll('input[type=checkbox]')) {
		box.disabled = install?.status === 'installing' || (!state.ai.fits && !state.ai.chosen)
	}
	for (const box of $('ai').querySelectorAll('input[type=radio]')) {
		box.disabled = install?.status === 'installing' || !state.ai.fits || !state.ai.chosen
	} // a Model can be picked while the row is on and the install waits
	$('steps').replaceChildren(...(install?.steps || []).map((step) => item(step.name, step.status, STEP_STATES[step.status], step.reason)))
	$('progress').replaceChildren(...(install?.containers || []).map((c) => item(c.name, c.state, STATES[c.state])))
	const preparing = state.ai.card?.status === 'installing'
	$('install').disabled = preparing
	if (preparing) {
		followCard()
	}
	if (!install) {
		status('install-status', '')
	} else if (install.status === 'failed') {
		status('install-status', 'Algunos pasos no se completaron; su motivo está en rojo. Presiona «Reintentar».', true)
	} else if (install.status === 'done') {
		status('install-status', 'La instalación terminó.')
		if (jump) {
			listo(state.address.name, state.install.sheet_pending, state.calls)
		}
	} else {
		status(
			'install-status',
			install.error
			|| 'Instalando: cada paso sigue por sí solo; descargar e iniciar los contenedores puede tardar varios minutos.',
			Boolean(install.error),
		)
		polling = setTimeout(() => api('GET', '/api/state').then(follow, () => follow(state)), 3000)
	}
}

// «IA», off by default: the choice is kept, and once «Instalar» was pressed its step runs again. So is the Model
// picked: another fitting one changes what the step installs.
/**
 *
 * @param event
 */
async function chooseAi(event) {
	const box = event.target
	const body = box.type === 'radio' ? { model: box.value } : { on: box.checked }
	try {
		await api('POST', '/api/ai', body)
		follow(await api('GET', '/api/state'))
	} catch (e) {
		if (box.type === 'checkbox') {
			box.checked = !box.checked
		} else {
			await revisar()
		} // the radio returns to the Model the server holds picked
		status('install-status', e.message, true)
	}
}

/**
 *
 */
async function install() {
	$('install').hidden = true
	status('install-status', '')
	try {
		const optional = [...$('optional-apps').querySelectorAll('input:checked')].map((box) => box.value)
		await api('POST', '/api/install', { optional })
		follow(await api('GET', '/api/state'))
	} catch (e) {
		$('install').hidden = false
		status('install-status', e.message, true)
	}
}

// The Recovery sheet, downloaded when the operator asks for it: its key travels only in this answer, never in an
// address. Resolves once the server handed it over.
/**
 *
 */
function downloadSheet() {
	return new Promise((resolve) => {
		let url
		$('sheet').onclick = async () => {
			try {
				if (!url) {
					const { sheet, file } = await api('POST', '/api/sheet', {})
					url = { href: URL.createObjectURL(new Blob([sheet], { type: 'text/html;charset=utf-8' })), download: file }
				}
				Object.assign(document.createElement('a'), url).click()
				status('sheet-status', 'Hoja de recuperación descargada: imprímela o guárdala aparte del servidor.')
				resolve()
			} catch (e) {
				status('sheet-status', e.message, true)
			}
		}
	})
}

// «Listo»: the suite's address and whether this computer opens it. At a first install it is finished only once the
// Recovery sheet was downloaded. The wizard then hands over the passwords file, kept for the download, and closes; the
// page stays.
/**
 *
 * @param name
 * @param sheetPending whether the Recovery sheet is still to be downloaded
 * @param calls
 */
async function listo(name, sheetPending, calls) {
	if (sheetPending) {
		$('listo-title').textContent = 'Falta la hoja de recuperación'
	}
	show('listo')
	$('accounts-review').hidden = !(restored && sheetPending)
	$('suite-address').textContent = `https://${name}`
	$('suite-address').href = `https://${name}`
	for (const link of document.querySelectorAll('.step-link')) {
		link.disabled = true
	}
	reach(name)
	if (calls) {
		$('calls-port').hidden = false
		$('calls-port').textContent = `Las videollamadas usan el puerto ${calls} (TCP y UDP) de este servidor: dale este dato a quien administra la red del establecimiento.`
	}
	try {
		const storage = await api('GET', '/api/storage')
		const files = storage.disks.find((disk) => disk.id === storage.files)
		$('files-place').textContent = `Los archivos del personal quedan en: ${files ? diskName(files) : storage.files}.`
		$('backups-place').textContent = `La copia de seguridad: ${backupPlace(storage)}`
	} catch {
		$('files-place').textContent = $('backups-place').textContent = ''
	}
	if (sheetPending) {
		$('sheet-lead').hidden = $('sheet').hidden = false
		await downloadSheet()
		$('sheet-lead').hidden = true
	}
	$('listo-title').textContent = 'Listo'
	try {
		const { passwords, file } = await api('POST', '/api/close', {})
		$('passwords').href = URL.createObjectURL(new Blob([passwords], { type: 'text/plain;charset=utf-8' }))
		$('passwords').download = file
		$('passwords').hidden = false
		status('closed', 'El asistente de instalación se cerró y su enlace ya no funciona. Descarga ahora el archivo de '
		+ 'contraseñas, con la del administrador de la suite, la frase de contraseña de la página de AIO y la contraseña '
		+ 'de cifrado de las copias de seguridad, sin la cual no se pueden restaurar, y guárdalo en un lugar seguro. Una '
		+ 'copia queda en el servidor, legible solo por root.')
	} catch {
		status('closed', 'No se pudo confirmar el cierre del asistente. Vuelve a ejecutar el comando de instalación: si el '
		+ 'asistente sigue abierto, imprimirá un enlace nuevo para descargar el archivo de contraseñas; si ya se cerró, '
		+ 'indicará dónde quedó en el servidor.', true)
	}
}

/**
 *
 */
function startMap() {
	map = L.map('map').setView(CHILE, 4)
	const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
		maxZoom: 19,
		attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
	})
	tiles.once('tileerror', () => {
		$('map-error').hidden = false
	})
	tiles.addTo(map)
	map.on('click', (e) => selected && place({ latitude: e.latlng.lat, longitude: e.latlng.lng }))
}

/**
 *
 */
async function start() {
	let state
	try {
		await openLink()
		state = await api('GET', '/api/state')
		register = await api('GET', '/api/register')
	} catch (e) {
		return locked(e.message)
	}
	showHeader(state)
	$('register-date').textContent = ` del ${register.date.split('-').reverse().join('-')}`
	fillFilters()
	startMap()
	const open = {
		centro: () => show('centro'),
		direccion,
		equipos,
		almacenamiento,
		revisar,
		listo: () => api('GET', '/api/state').then((now) => listo(now.address.name, now.install.sheet_pending, now.calls), (e) => say(e.message, true)),
	}
	for (const link of document.querySelectorAll('.step-link')) {
		link.addEventListener('click', () => open[link.dataset.step]())
	}
	$('retry').addEventListener('click', direccion)
	$('continue').addEventListener('click', () => restored ? almacenamiento() : equipos())
	for (const list of ['sectors', 'programs', 'unidades']) {
		$(list).addEventListener('input', () => {
			clearTimeout(typing)
			edits++
			$('people-template').disabled = true
			status('teams-status', '')
			typing = setTimeout(keepTeams, 400)
		})
	}
	$('teams-save').addEventListener('click', keepTeams)
	$('people-template').addEventListener('click', template)
	$('people-file').addEventListener('change', upload)
	$('people').addEventListener('change', () => {
		$('retire').disabled = !ticked().length
		$('retire-confirm').hidden = true
	})
	$('retire').addEventListener('click', askRetire)
	$('retire-yes').addEventListener('click', retire)
	$('retire-no').addEventListener('click', () => {
		$('retire-confirm').hidden = true
	})
	$('teams-continue').addEventListener('click', async () => (await keepTeams()) && almacenamiento())
	$('storage-continue').addEventListener('click', revisar)
	$('storage-files').addEventListener('change', choosePlace)
	$('storage-backups').addEventListener('change', choosePlace)
	$('ssh-test').addEventListener('click', testRemote)
	$('install').addEventListener('click', install)
	$('ai').addEventListener('change', chooseAi)
	$('log').addEventListener('scroll', () => {
		const log = $('log')
		following = log.scrollTop + log.clientHeight >= log.scrollHeight - 1
	})
	restored = state.restore?.status === 'done'
	if (state.centre) {
		select({ ...state.centre, point: state.centre.official_point }, state.centre.point)
		confirmed(state.centre)
	}
	if (state.restore && !restored && (state.restore.status === 'running' || state.restore.files)) {
		copias()
	} else if (state.install?.status === 'done') {
		follow(state)
	} else if (state.install) {
		revisar()
	} else if (state.centre) {
		direccion()
	} else {
		show('inicio')
		// advice alone: the first page is there without it
		api('GET', '/api/neighbour').then(({ ports }) => {
			$('shared').hidden = !ports.length
		}, () => {})
	}
	$('new-install').addEventListener('click', () => show('centro'))
	$('restore').addEventListener('click', copias)
	$('copies-back').addEventListener('click', () => show('inicio'))
	$('copies-disks-again').addEventListener('click', copias)
	$('copies').addEventListener('submit', lookForCopies)
	$('restore-copy').addEventListener('submit', restoreCopy)
	$('copies').addEventListener('change', (event) => {
		if (event.target.name === 'copies') {
			copiesPlace()
		}
	})
	const form = $('search')
	form.addEventListener('submit', (e) => e.preventDefault())
	form.region.addEventListener('change', fillComunas)
	form.addEventListener('input', search)
	form.addEventListener('change', search)
	$('confirm').addEventListener('click', confirm)
	$('reset').addEventListener('click', () => place(selected.point))
	search()
}

start()
