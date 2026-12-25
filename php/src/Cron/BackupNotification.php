<?php
declare(strict_types=1);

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

$backupExitCode = $dockerActionManager->GetBackupcontainerExitCode();

// APS: daily-backup.sh says when the backup failed, the borg container having run or not, and what held the update back
$backupFailed = getenv('BACKUP_FAILED') === '1' || $backupExitCode > 0;

$heldBack = match (getenv('UPDATE_HELD_BACK')) {
    '1' => 'La actualización de esta noche quedó retenida porque la copia de seguridad falló: APS Conecta Gestión sigue en la versión de antes y se actualizará la próxima noche en que la copia resulte bien. ',
    'failed-release' => 'La actualización de esta noche quedó retenida porque la versión nueva falló en este servidor: APS Conecta Gestión sigue en la versión de antes y se actualizará cuando haya otra más nueva. ',
    default => '',
};

if ($backupExitCode === 0 && !$backupFailed) {
    if ($heldBack === '' && getenv('SEND_SUCCESS_NOTIFICATIONS') === "0") {
        error_log("Daily backup successful! Only logging successful backup and not sending backup notification since that has been disabled! You can get further info by looking at the backup logs in the AIO interface.");
    } else {
        $dockerActionManager->sendNotification($nextcloudContainer, '¡Copia de seguridad diaria exitosa!', $heldBack . 'Puedes ver más detalles en los registros de copias de seguridad de la interfaz de AIO de APS Conecta Gestión.');
    }
}

if ($backupFailed) {
    $dockerActionManager->sendNotification($nextcloudContainer, '¡Falló la copia de seguridad diaria!', $heldBack . 'Puedes ver más detalles en los registros de copias de seguridad de la interfaz de AIO de APS Conecta Gestión.');
}
