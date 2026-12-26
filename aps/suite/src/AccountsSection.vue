<!--
  - SPDX-FileCopyrightText: 2026 APS Conecta
  - SPDX-License-Identifier: AGPL-3.0-or-later
-->
<!-- The Accounts review after a restore: who has left is marked, and one button disables them and opens the suite. -->
<template>
	<NcSettingsSection
		name="Revisión de cuentas"
		description="Se restauró una copia de seguridad, y con ella volvieron las cuentas y contraseñas de ese día.">
		<NcNoteCard v-if="error" type="error" :text="error" />
		<NcNoteCard v-if="open" type="success" text="La suite está abierta para todos." />
		<template v-else-if="accounts">
			<p>Por ahora solo entran los administradores. Marca las cuentas de quienes ya no trabajan aquí. Al abrir la suite quedan desactivadas y no pueden entrar.</p>
			<ul class="accounts" aria-label="Cuentas por revisar">
				<li v-for="account in accounts" :key="account.uid">
					<NcCheckboxRadioSwitch
						v-model="left"
						:value="account.uid"
						name="accounts-review"
						:disabled="saving">
						{{ account.name }} ({{ account.uid }}){{ account.admin ? ' · Administrador' : '' }}
						<span class="used">{{ account.used ? `Último uso: ${account.used}` : 'Nunca se ha usado' }}</span>
					</NcCheckboxRadioSwitch>
				</li>
			</ul>
			<NcButton variant="primary" :disabled="saving" @click="confirm">
				{{ button }}
			</NcButton>
		</template>
	</NcSettingsSection>
</template>

<script>
import NcButton from '@nextcloud/vue/components/NcButton'
import NcCheckboxRadioSwitch from '@nextcloud/vue/components/NcCheckboxRadioSwitch'
import NcNoteCard from '@nextcloud/vue/components/NcNoteCard'
import NcSettingsSection from '@nextcloud/vue/components/NcSettingsSection'
import { ask } from './api.js'

export default {
	name: 'AccountsSection',
	components: { NcButton, NcCheckboxRadioSwitch, NcNoteCard, NcSettingsSection },
	emits: ['changed'],
	data() {
		return { accounts: null, left: [], open: false, saving: false, error: '' }
	},

	computed: {
		button() {
			const many = this.left.length
			return many === 0
				? 'Abrir la suite sin desactivar cuentas'
				: `Desactivar ${many} ${many === 1 ? 'cuenta' : 'cuentas'} y abrir la suite`
		},
	},

	async mounted() {
		try {
			this.accounts = await ask('GET', 'accounts-review')
		} catch {
			this.error = 'No se pudieron leer las cuentas. Recarga la página en unos minutos.'
		}
	},

	methods: {
		async confirm() {
			this.saving = true
			this.error = ''
			try {
				await ask('POST', 'accounts-review', { disable: this.left })
				this.open = true
				this.$emit('changed')
			} catch {
				this.error = 'No se pudo terminar la revisión. Recarga la página e inténtalo de nuevo.'
			}
			this.saving = false
		},
	},
}
</script>

<style scoped>
.accounts {
	margin-block: calc(2 * var(--default-grid-baseline));
}

.used {
	display: block;
	color: var(--color-text-maxcontrast);
}
</style>
