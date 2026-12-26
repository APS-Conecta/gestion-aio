<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- Where the nightly backup goes and how the last one ended, as AIO holds them, and the change to another destination,
  which AIO tests before it takes it. -->
<template>
	<NcSettingsSection
		name="Copias de seguridad"
		description="En la ventana nocturna la suite guarda una copia de seguridad en un solo destino.">
		<NcNoteCard v-if="error" type="error" :text="error" />
		<div v-if="backup" class="backup">
			<NcNoteCard v-if="backup.failed" type="error" text="La última copia de seguridad falló." />
			<NcNoteCard v-if="left" type="success">
				Desde la próxima noche las copias se guardan en el destino nuevo. Las anteriores siguen en {{ left }}. Anota
				el destino nuevo en tu hoja de recuperación: la clave es la misma.
			</NcNoteCard>
			<dl>
				<dt>Destino</dt>
				<dd>{{ backup.destination || 'No hay un destino configurado.' }}</dd>
				<dt>{{ backup.failed ? 'Última copia que resultó bien' : 'Última copia' }}</dt>
				<dd>{{ backup.last ?? 'Todavía no hay copias.' }}</dd>
			</dl>
			<NcButton v-if="!places" :disabled="busy" @click="open">
				Cambiar el destino
			</NcButton>
			<div v-else class="change">
				<fieldset :disabled="busy">
					<legend>¿Dónde se guardan las próximas copias?</legend>
					<NcCheckboxRadioSwitch
						v-for="place in places"
						:key="place.folder"
						v-model="chosen"
						type="radio"
						name="backup-destination"
						:value="place.folder"
						:disabled="busy || place.reason !== null">
						{{ place.disk || 'Este servidor' }}: {{ place.folder }} ({{ place.reason || room(place) }})
					</NcCheckboxRadioSwitch>
					<NcCheckboxRadioSwitch
						v-model="chosen"
						type="radio"
						name="backup-destination"
						value="ssh"
						:disabled="busy">
						Otro computador (SSH)
					</NcCheckboxRadioSwitch>
					<div v-if="chosen === 'ssh'" class="computer">
						<NcTextField
							v-model="ssh.host"
							label="Nombre o dirección"
							:disabled="busy" />
						<NcTextField
							v-model="ssh.port"
							label="Puerto"
							type="number"
							min="1"
							max="65535"
							:disabled="busy" />
						<NcTextField
							v-model="ssh.user"
							label="Usuario"
							autocomplete="off"
							:disabled="busy" />
						<NcTextField
							v-model="ssh.folder"
							label="Carpeta"
							:disabled="busy" />
						<template v-if="publicKey">
							<p>
								Esta línea es la clave pública de este servidor. Agrégala en el otro computador a las claves
								autorizadas de ese usuario o, en un servicio de copias con Borg, a las de tu cuenta:
							</p>
							<code>{{ publicKey }}</code>
						</template>
					</div>
				</fieldset>
				<p>
					Las copias anteriores se quedan donde están. Para usar un disco nuevo, conéctalo al servidor y ejecuta en
					él: <code>sudo aps-conecta disco</code>
				</p>
				<NcNoteCard v-if="refused" type="error" :text="refused" />
				<div class="actions">
					<NcButton variant="primary" :disabled="busy || !chosen" @click="move">
						{{ busy ? 'Probando el destino…' : 'Probar y guardar' }}
					</NcButton>
					<NcButton :disabled="busy" @click="places = null">
						Cancelar
					</NcButton>
				</div>
			</div>
		</div>
	</NcSettingsSection>
</template>

<script>
import NcButton from '@nextcloud/vue/components/NcButton'
import NcCheckboxRadioSwitch from '@nextcloud/vue/components/NcCheckboxRadioSwitch'
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import NcTextField from '@nextcloud/vue/components/NcTextField'
import { ask } from './api.js'

export default {
	name: 'BackupSection',
	components: { NcButton, NcCheckboxRadioSwitch, NcNoteCard, NcSettingsSection, NcTextField },
	emits: ['changed'],
	data() {
		return {
			backup: null,
			places: null,
			chosen: '',
			ssh: { host: '', port: 22, user: '', folder: '' },
			publicKey: '',
			left: '',
			busy: false,
			error: '',
			refused: '',
		}
	},

	async mounted() {
		try {
			this.backup = await ask('GET', 'backup')
		} catch {
			this.error = 'No se pudo leer dónde se guardan las copias de seguridad. Recarga la página en unos minutos.'
		}
	},

	methods: {
		room: (place) => `${Math.floor(place.free / 1e9)} GB libres`,

		async open() {
			this.busy = true
			this.error = this.left = this.refused = this.chosen = ''
			try {
				this.places = await ask('GET', 'backup-places')
			} catch {
				this.error = 'No se pudieron leer los discos de este servidor. Inténtalo de nuevo en unos minutos.'
			}
			this.busy = false
		},

		async move() {
			this.busy = true
			this.refused = ''
			const held = this.backup.destination
			const { host, port, user, folder } = this.ssh
			const destination = this.chosen === 'ssh'
				? { ssh: { host: host.trim(), port: Number(port), user: user.trim(), folder: folder.trim() } }
				: { folder: this.chosen }
			try {
				this.backup = await ask('PUT', 'backup-destination', destination)
				this.places = null
				if (this.backup.destination !== held) {
					this.left = held
					this.$emit('changed')
				}
			} catch (error) {
				const answer = error.response?.data?.ocs?.data
				this.refused = answer?.message ?? 'No se pudo cambiar el destino. Inténtalo de nuevo en unos minutos.'
				this.publicKey = answer?.key ?? this.publicKey
			}
			this.busy = false
		},
	},
}
</script>

<style scoped>
.backup, .change, .computer {
	display: flex;
	flex-direction: column;
	gap: calc(3 * var(--default-grid-baseline));
	max-width: 600px;
}

.backup {
	align-items: start;
}

/* Nextcloud's own style sets a dt and its dd side by side, in columns a phone cuts. */
dt, dd {
	display: block;
	width: auto;
	margin: 0;
	padding: 0;
	text-align: start;
}

dt {
	color: var(--color-text-maxcontrast);
}

dd {
	margin-block-end: calc(2 * var(--default-grid-baseline));
}

dd, code, legend {
	overflow-wrap: anywhere;
}

fieldset {
	min-width: 0;
}

.computer {
	padding-block: calc(2 * var(--default-grid-baseline));
}

.actions {
	display: flex;
	flex-wrap: wrap;
	gap: calc(2 * var(--default-grid-baseline));
}
</style>
