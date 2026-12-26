<?php

// SPDX-FileCopyrightText: 2026 APS Conecta
// SPDX-License-Identifier: AGPL-3.0-or-later

declare(strict_types=1);

namespace OCA\ApsSuite\Controller;

use OCA\ApsSuite\Aio;
use OCA\ApsSuite\History;
use OCP\AppFramework\Http;
use OCP\AppFramework\Http\Attribute\ApiRoute;
use OCP\AppFramework\Http\DataResponse;
use OCP\AppFramework\OCSController;
use OCP\IRequest;

/** The Components an administrator turns on or off: AIO keeps the choice and applies it in the ventana nocturna. */
class ComponentsController extends OCSController {
	/** Each Component the place shows, by AIO's name for it: its name, how a sentence names it, and what staff lose while it is off. A new one is one more line. */
	private const COMPONENTS = [
		'talk' => ['Talk', 'Talk', 'Mientras esté apagado, nadie puede chatear ni hacer llamadas. Las conversaciones se guardan y vuelven cuando lo enciendas.'],
		'eurooffice' => ['Euro-Office', 'Euro-Office', 'Mientras esté apagado, los documentos, las planillas y las presentaciones no se pueden abrir ni editar en la suite: hay que descargarlos. Los archivos no cambian.'],
		'clamav' => ['Antivirus', 'el antivirus', 'Mientras esté apagado, nadie revisa si los archivos que se suben tienen virus. Cuando lo enciendas, revisará también los que se subieron entretanto.'],
		'fulltextsearch' => ['Búsqueda de texto completo', 'la búsqueda de texto completo', 'Mientras esté apagada, los archivos se encuentran por su nombre y no por lo que dicen. Cuando la enciendas, volverá a encontrarlos por su contenido, también los que cambiaron entretanto.'],
	];

	public function __construct(
		IRequest $request,
		private Aio $aio,
		private History $history,
	) {
		parent::__construct('aps_suite', $request);
	}

	#[ApiRoute(verb: 'GET', url: '/api/v1/components')]
	public function components(): DataResponse {
		try {
			return new DataResponse($this->shown($this->aio->components()));
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo leer la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
	}

	#[ApiRoute(verb: 'PUT', url: '/api/v1/components')]
	public function chooseComponent(string $component, bool $enabled): DataResponse {
		if (!isset(self::COMPONENTS[$component])) {
			return new DataResponse(['message' => 'La suite no tiene ese componente.'], Http::STATUS_BAD_REQUEST);
		}
		try {
			$components = $this->aio->components();
			['on' => $on, 'chosen' => $chosen, 'refused' => $refused] = $components[$component];
			if ($enabled && !$on && $refused !== null) {
				return new DataResponse(['message' => $refused], Http::STATUS_CONFLICT);
			}
			if ($enabled !== $chosen) {
				$this->aio->change($component, $enabled);
			}
			$components[$component]['chosen'] = $enabled;
			$shown = $this->shown($components);
		} catch (\Throwable) {
			return new DataResponse(['message' => 'No se pudo cambiar la configuración de AIO.'], Http::STATUS_BAD_GATEWAY);
		}
		if ($enabled !== $chosen) {
			$named = self::COMPONENTS[$component][1];
			$this->history->add($enabled === $on
				? ($on ? "Canceló apagar $named." : "Canceló encender $named.")
				: ($enabled ? 'Encendió' : 'Apagó') . " $named a partir de la próxima ventana nocturna.");
		}
		return new DataResponse($shown);
	}

	/** @return list<array{id: string, name: string, lost: string, on: bool, chosen: bool, refused: ?string}> */
	private function shown(array $held): array {
		$shown = [];
		foreach (self::COMPONENTS as $id => [$name, , $lost]) {
			$shown[] = ['id' => $id, 'name' => $name, 'lost' => $lost] + $held[$id];
		}
		return $shown;
	}
}
