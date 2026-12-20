<?php
declare(strict_types=1);
/*
 * Côté serveur seulement (jamais dans public/), à lancer en www-data :
 *   sudo -u www-data php outils/journaux.php code              nouveau code d'assistance (l'ancien ne marche plus)
 *   sudo -u www-data php outils/journaux.php liste             PC inscrits, dernière nouvelle, envois
 *   sudo -u www-data php outils/journaux.php demander <nom>    le PC enverra ses journaux à sa prochaine nouvelle
 *   sudo -u www-data php outils/journaux.php dernier <nom>     chemin de son dernier envoi
 *   sudo -u www-data php outils/journaux.php retirer <nom>     le PC n'est plus inscrit
 * <nom> : le nom donné au PC ou le début de son identifiant.
 */
if (PHP_SAPI !== 'cli') {
    exit(1);
}
$dossier = getenv('PHANTOM_JOURNAUX') ?: dirname(__DIR__) . '/var/phantomstation-journaux';
@mkdir("$dossier/appareils", 0750, true);
@mkdir("$dossier/envois", 0750, true);
$commande = $argv[1] ?? '';
$qui = $argv[2] ?? '';

function phantom_pcs(string $dossier): array
{
    $pcs = [];
    foreach (glob("$dossier/appareils/*.json") ?: [] as $chemin) {
        $fiche = json_decode((string) file_get_contents($chemin), true);
        if (is_array($fiche)) {
            $pcs[basename($chemin, '.json')] = $fiche;
        }
    }
    return $pcs;
}

function phantom_trouver(string $dossier, string $qui): string
{
    $trouves = array_keys(array_filter(phantom_pcs($dossier),
        static fn ($f, $id) => $qui !== '' && (strcasecmp((string) $f['nom'], $qui) === 0 || str_starts_with($id, strtolower($qui))),
        ARRAY_FILTER_USE_BOTH));
    if (count($trouves) !== 1) {
        fwrite(STDERR, count($trouves) ? "Plusieurs PC correspondent, donner le début de l'identifiant.\n" : "Aucun PC inscrit sous ce nom.\n");
        exit(2);
    }
    return $trouves[0];
}

switch ($commande) {
    case 'code':
        $lettres = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';
        $code = '';
        for ($i = 0; $i < 16; $i++) {
            $code .= $lettres[random_int(0, strlen($lettres) - 1)];
        }
        file_put_contents("$dossier/code.sha256", hash('sha256', $code) . "\n", LOCK_EX);
        echo implode('-', str_split($code, 4)), "\n";
        break;
    case 'liste':
        $maintenant = time();
        foreach (phantom_pcs($dossier) as $id => $fiche) {
            $envois = glob("$dossier/envois/$id/*.zip") ?: [];
            printf("%s  %-20s  dernière nouvelle il y a %s s  %d envoi(s)%s\n", $id, $fiche['nom'], $maintenant - (int) $fiche['vu'],
                count($envois), is_file("$dossier/appareils/$id.demande") ? '  (demande en attente)' : '');
        }
        break;
    case 'demander':
        $id = phantom_trouver($dossier, $qui);
        $demande = bin2hex(random_bytes(8));
        file_put_contents("$dossier/appareils/$id.demande", $demande . "\n", LOCK_EX);
        echo "Demande $demande envoyée à $id.\n";
        break;
    case 'dernier':
        $id = phantom_trouver($dossier, $qui);
        $envois = glob("$dossier/envois/$id/*.zip") ?: [];
        sort($envois);
        echo $envois ? end($envois) . "\n" : "Aucun envoi.\n";
        break;
    case 'retirer':
        $id = phantom_trouver($dossier, $qui);
        @unlink("$dossier/appareils/$id.json");
        @unlink("$dossier/appareils/$id.demande");
        echo "$id n'est plus inscrit.\n";
        break;
    default:
        fwrite(STDERR, "Commandes : code, liste, demander <nom>, dernier <nom>, retirer <nom>\n");
        exit(2);
}
