<?php
declare(strict_types=1);
/*
 * PhantomStation : journaux récupérables à la demande.
 *
 * Seul un PC inscrit avec le code d'assistance peut envoyer quelque chose. Le code n'est
 * pas dans le dépôt : le serveur n'en garde que l'empreinte (code.sha256, faite par
 * outils/journaux.php). Un PC ne fait qu'attendre une demande, puis envoie ses journaux.
 *
 * POST {"action":"inscrire","code":"…","appareil":"<32 hexa>","cle":"<64 hexa>","nom":"Portable"} -> {"ok":true}
 * POST {"action":"attente","appareil":"…","cle":"…"}  -> {"demande":null} ou {"demande":"<16 hexa>"}
 * POST {"action":"retirer","appareil":"…","cle":"…"}  -> {"ok":true}   (le PC se désinscrit)
 * POST corps zip, Content-Type application/zip, en-têtes X-Phantom-Appareil, X-Phantom-Cle et
 *      X-Phantom-Demande (<16 hexa> ou "manuel")    -> {"ok":true}
 */
const PHANTOM_ENVOI_MAX = 64 * 1024 * 1024;   // taille d'un envoi
const PHANTOM_ENVOIS_GARDES = 10;              // envois gardés par PC
const PHANTOM_ESSAIS_PAR_JOUR = 20;            // codes faux acceptés par adresse et par jour

function phantom_hexa(mixed $valeur, int $longueur): ?string
{
    return is_string($valeur) && preg_match('/\A[0-9a-f]{' . $longueur . '}\z/', $valeur) ? $valeur : null;
}

/** Le PC inscrit sous cet identifiant, si la clé est la bonne. */
function phantom_appareil(string $dossier, mixed $appareil, mixed $cle): ?array
{
    $appareil = phantom_hexa($appareil, 32);
    $cle = phantom_hexa($cle, 64);
    if ($appareil === null || $cle === null) {
        return null;
    }
    $fiche = json_decode((string) @file_get_contents("$dossier/appareils/$appareil.json"), true);
    if (!is_array($fiche) || !is_string($fiche['cle'] ?? null) || !hash_equals($fiche['cle'], hash('sha256', $cle))) {
        return null;
    }
    return ['id' => $appareil] + $fiche;
}

/** Compte un code faux pour cette adresse ; faux = trop d'essais aujourd'hui. */
function phantom_essai(string $dossier, string $adresse, int $maintenant, bool $compter): bool
{
    $chemin = "$dossier/essais.json";
    $fichier = @fopen($chemin, 'c+');
    if (!$fichier || !flock($fichier, LOCK_EX)) {
        return false;
    }
    try {
        $etat = json_decode((string) stream_get_contents($fichier), true);
        $jour = gmdate('Y-m-d', $maintenant);
        if (!is_array($etat) || ($etat['jour'] ?? '') !== $jour || !is_string($etat['sel'] ?? null)) {
            $etat = ['jour' => $jour, 'sel' => bin2hex(random_bytes(16)), 'faux' => []];
        }
        $cle = 'a' . substr(hash('sha256', $etat['sel'] . $adresse), 0, 16);
        $faux = (int) ($etat['faux'][$cle] ?? 0);
        if ($compter) {
            $etat['faux'][$cle] = ++$faux;
            rewind($fichier);
            ftruncate($fichier, 0);
            fwrite($fichier, json_encode($etat, JSON_THROW_ON_ERROR));
            fflush($fichier);
        }
        return $faux < PHANTOM_ESSAIS_PAR_JOUR;
    } finally {
        flock($fichier, LOCK_UN);
        fclose($fichier);
    }
}

/** @return array{0:int,1:array<string,mixed>} code HTTP et réponse */
function phantom_journaux(string $dossier, string $methode, array $entetes, string $corps, $flux, string $adresse, int $maintenant): array
{
    if ($methode !== 'POST') {
        return [405, ['erreur' => 'Demande invalide.']];
    }
    foreach (['', '/appareils', '/envois'] as $sous) {
        if (!is_dir($dossier . $sous) && !@mkdir($dossier . $sous, 0750, true) && !is_dir($dossier . $sous)) {
            return [503, ['erreur' => 'Service indisponible.']];
        }
    }

    // Envoi des journaux : le corps est lu par morceaux, jamais en entier en mémoire.
    if (str_starts_with(strtolower($entetes['content-type'] ?? ''), 'application/zip')) {
        $pc = phantom_appareil($dossier, $entetes['x-phantom-appareil'] ?? null, $entetes['x-phantom-cle'] ?? null);
        $demande = $entetes['x-phantom-demande'] ?? '';
        if ($pc === null || ($demande !== 'manuel' && phantom_hexa($demande, 16) === null)) {
            return [403, ['erreur' => 'PC non inscrit.']];
        }
        $rangement = "$dossier/envois/{$pc['id']}";
        if (!is_dir($rangement) && !@mkdir($rangement, 0750) && !is_dir($rangement)) {
            return [503, ['erreur' => 'Service indisponible.']];
        }
        $provisoire = "$rangement/.envoi-" . bin2hex(random_bytes(6));
        $sortie = @fopen($provisoire, 'xb');
        if (!$sortie) {
            return [503, ['erreur' => 'Service indisponible.']];
        }
        $recu = 0;
        try {
            while (!feof($flux)) {
                $morceau = fread($flux, 1 << 20);
                if ($morceau === false) {
                    break;
                }
                $recu += strlen($morceau);
                if ($recu > PHANTOM_ENVOI_MAX) {
                    fclose($sortie);
                    @unlink($provisoire);
                    return [413, ['erreur' => 'Envoi trop gros.']];
                }
                fwrite($sortie, $morceau);
            }
        } finally {
            if (is_resource($sortie)) {
                fclose($sortie);
            }
        }
        $debut = (string) @file_get_contents($provisoire, false, null, 0, 4);
        if ($recu < 22 || ($debut !== "PK\x03\x04" && $debut !== "PK\x05\x06")) {
            @unlink($provisoire);
            return [400, ['erreur' => 'Envoi invalide.']];
        }
        rename($provisoire, "$rangement/" . gmdate('Ymd-His', $maintenant) . "-$demande.zip");
        $attendue = "$dossier/appareils/{$pc['id']}.demande";
        if ($demande !== 'manuel' && trim((string) @file_get_contents($attendue)) === $demande) {
            @unlink($attendue);
        }
        $envois = glob("$rangement/*.zip") ?: [];
        sort($envois);
        foreach (array_slice($envois, 0, max(0, count($envois) - PHANTOM_ENVOIS_GARDES)) as $vieux) {
            @unlink($vieux);
        }
        return [200, ['ok' => true]];
    }

    $recu = strlen($corps) <= 1024 ? json_decode($corps, true) : null;
    $action = is_array($recu) ? ($recu['action'] ?? null) : null;
    if ($action === 'inscrire') {
        $appareil = phantom_hexa($recu['appareil'] ?? null, 32);
        $cle = phantom_hexa($recu['cle'] ?? null, 64);
        $nom = $recu['nom'] ?? '';
        $code = $recu['code'] ?? null;
        if ($appareil === null || $cle === null || !is_string($code) || strlen($code) > 64
            || !is_string($nom) || !preg_match('/\A[\p{L}\p{N} ._\'-]{1,40}\z/u', $nom)) {
            return [400, ['erreur' => 'Demande invalide.']];
        }
        if (!phantom_essai($dossier, $adresse, $maintenant, false)) {
            return [429, ['erreur' => 'Trop d’essais aujourd’hui.']];
        }
        $attendu = trim((string) @file_get_contents("$dossier/code.sha256"));
        $donne = strtoupper((string) preg_replace('/[^0-9A-Za-z]/', '', $code));
        if (!preg_match('/\A[0-9a-f]{64}\z/', $attendu) || !hash_equals($attendu, hash('sha256', $donne))) {
            phantom_essai($dossier, $adresse, $maintenant, true);
            return [403, ['erreur' => 'Code d’assistance refusé.']];
        }
        $fiche = ['cle' => hash('sha256', $cle), 'nom' => $nom, 'inscrit' => $maintenant, 'vu' => $maintenant];
        file_put_contents("$dossier/appareils/$appareil.json", json_encode($fiche, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR), LOCK_EX);
        return [200, ['ok' => true]];
    }
    if ($action !== 'attente' && $action !== 'retirer') {
        return [400, ['erreur' => 'Demande invalide.']];
    }
    $pc = phantom_appareil($dossier, $recu['appareil'] ?? null, $recu['cle'] ?? null);
    if ($pc === null) {
        return [403, ['erreur' => 'PC non inscrit.']];
    }
    if ($action === 'retirer') {
        @unlink("$dossier/appareils/{$pc['id']}.json");
        @unlink("$dossier/appareils/{$pc['id']}.demande");
        return [200, ['ok' => true]];
    }
    $fiche = ['cle' => $pc['cle'], 'nom' => $pc['nom'], 'inscrit' => $pc['inscrit'], 'vu' => $maintenant];
    file_put_contents("$dossier/appareils/{$pc['id']}.json", json_encode($fiche, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR), LOCK_EX);
    $demande = phantom_hexa(trim((string) @file_get_contents("$dossier/appareils/{$pc['id']}.demande")), 16);
    return [200, ['demande' => $demande]];
}

if (!defined('PHANTOM_SANS_REPONSE')) {
    $entetes = [];
    foreach ($_SERVER as $nom => $valeur) {
        if (str_starts_with($nom, 'HTTP_X_PHANTOM_')) {
            $entetes[strtolower(str_replace('_', '-', substr($nom, 5)))] = (string) $valeur;
        }
    }
    $entetes['content-type'] = (string) ($_SERVER['CONTENT_TYPE'] ?? '');
    $zip = str_starts_with(strtolower($entetes['content-type']), 'application/zip');
    $flux = fopen('php://input', 'rb');
    [$code, $reponse] = phantom_journaux(
        getenv('PHANTOM_JOURNAUX') ?: dirname(__DIR__) . '/var/phantomstation-journaux',
        $_SERVER['REQUEST_METHOD'] ?? 'GET',
        $entetes,
        $zip ? '' : (string) stream_get_contents($flux, 1100),
        $flux,
        $_SERVER['REMOTE_ADDR'] ?? '',
        time()
    );
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode($reponse, JSON_UNESCAPED_UNICODE);
}
