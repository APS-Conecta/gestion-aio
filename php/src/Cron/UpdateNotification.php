<?php
declare(strict_types=1);

// APS: with automatic updates on (cron.sh says it), an update left after the night is one it could not download or held
// back, and the suite app or the backup's notice tells that already
if (getenv('DAILY_BACKUP') === '1' && getenv('AUTOMATIC_UPDATES') === '1') {
    exit;
}

// increase memory limit to 2GB
ini_set('memory_limit', '2048M');

use DI\Container;

require __DIR__ . '/../../vendor/autoload.php';

$container = \AIO\DependencyInjection::GetContainer();

/** @var \AIO\Docker\DockerActionManager $dockerActionManager */
$dockerActionManager = $container->get(\AIO\Docker\DockerActionManager::class);
/** @var \AIO\ContainerDefinitionFetcher $containerDefinitionFetcher */
$containerDefinitionFetcher = $container->get(\AIO\ContainerDefinitionFetcher::class);

$id = 'nextcloud-aio-nextcloud';
$nextcloudContainer = $containerDefinitionFetcher->GetContainerById($id);

$isMastercontainerUpdateAvailable = $dockerActionManager->IsMastercontainerUpdateAvailable();
$isAnyUpdateAvailable = $dockerActionManager->isAnyUpdateAvailable();

if ($isMastercontainerUpdateAvailable === true) {
    $dockerActionManager->sendNotification($nextcloudContainer, '¡Hay una actualización del mastercontainer de APS Conecta Gestión!', 'Abre la interfaz de AIO de APS Conecta Gestión para actualizarlo. Si no deseas hacerlo manualmente cada vez, activa en esa interfaz la copia de seguridad diaria, que también actualiza automáticamente el mastercontainer.');
}

if ($isAnyUpdateAvailable === true) {
    $dockerActionManager->sendNotification($nextcloudContainer, '¡Hay actualizaciones de contenedores de APS Conecta Gestión!', 'Abre la interfaz de AIO de APS Conecta Gestión para actualizarlos. Si no deseas hacerlo manualmente cada vez, activa en esa interfaz la copia de seguridad diaria, que también actualiza automáticamente tus contenedores y sus aplicaciones.');
}
