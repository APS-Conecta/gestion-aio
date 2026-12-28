<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- How the suite is uninstalled: the three steps, the command to copy and the last backup, as AIO tells it. It is done
  on the server; here nothing changes. -->
<template>
	<NcSettingsSection
		name="Desinstalar la suite"
		description="Quita APS Conecta Gestión de este servidor. Se hace en el servidor mismo: el botón muestra los pasos y no elimina nada.">
		<NcButton @click="open">
			Desinstalar la suite
		</NcButton>
		<NcDialog
			v-if="shown"
			name="Desinstalar la suite"
			size="normal"
			@closing="shown = false">
			<div class="steps">
				<p class="aside">
					Se hace en el servidor, con una cuenta que pueda usar sudo. Aquí no se elimina nada.
				</p>
				<ol>
					<li>
						<strong>Avisa al personal.</strong> La suite se cierra para todos apenas empieza la desinstalación, y
						la dirección del centro deja de existir.
					</li>
					<li>
						<strong>Ejecuta este comando en el servidor:</strong>
						<code>{{ command }}</code>
					</li>
					<li>
						<strong>Abre el enlace que aparece.</strong> Una página te pregunta qué conservar, te pide confirmar y
						muestra el avance.
					</li>
				</ol>
				<p class="backup">
					{{ backup }}<br>
					Ten a mano la hoja de recuperación si piensas volver a instalar la suite con sus datos.
				</p>
				<NcNoteCard v-if="copied === false" type="warning" text="El navegador no copió el comando. Selecciónalo y cópialo a mano." />
			</div>
			<template #actions>
				<NcButton @click="shown = false">
					Cerrar
				</NcButton>
				<NcButton variant="primary" @click="copy">
					{{ copied ? 'Comando copiado' : 'Copiar el comando' }}
				</NcButton>
			</template>
		</NcDialog>
	</NcSettingsSection>
</template>

<script>
import NcButton from '@nextcloud/vue/components/NcButton'
import NcDialog from '@nextcloud/vue/components/NcDialog'
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import { ask } from './api.js'

export default {
	name: 'UninstallSection',
	components: { NcButton, NcDialog, NcNoteCard, NcSettingsSection },
	data() {
		return { shown: false, command: 'sudo aps-conecta desinstalar', copied: null, backup: '', asked: 0 }
	},

	methods: {
		async open() {
			this.shown = true
			this.copied = null
			this.backup = 'Leyendo la última copia de seguridad…'
			const asked = ++this.asked
			const backup = await ask('GET', 'backup').then(this.told, () => 'No se pudo leer la última copia de seguridad.')
			// The steps were opened again meanwhile: only the last answer counts.
			if (asked === this.asked) {
				this.backup = backup
			}
		},

		told({ failed, last }) {
			if (failed) {
				return 'La última copia de seguridad falló. ' + (last
					? `La última que resultó bien es del ${last}.`
					: 'Todavía no hay copias que hayan resultado bien.')
			}
			return last ? `Última copia de seguridad: ${last}, sin errores.` : 'Todavía no hay copias de seguridad.'
		},

		async copy() {
			try {
				await navigator.clipboard.writeText(this.command)
				this.copied = true
			} catch {
				this.copied = false
			}
		},
	},
}
</script>

<style scoped>
.steps {
	padding-block-end: calc(2 * var(--default-grid-baseline));
}

.aside {
	color: var(--color-text-maxcontrast);
}

ol {
	display: flex;
	flex-direction: column;
	gap: calc(4 * var(--default-grid-baseline));
	margin-block: calc(4 * var(--default-grid-baseline));
	padding-inline-start: calc(6 * var(--default-grid-baseline));
	list-style: decimal;
}

code {
	display: block;
	margin-block-start: calc(2 * var(--default-grid-baseline));
	padding: calc(3 * var(--default-grid-baseline));
	border-radius: var(--border-radius-element);
	background-color: var(--color-background-dark);
	overflow-wrap: anywhere;
}

.backup {
	padding: calc(3 * var(--default-grid-baseline));
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-element);
}
</style>
