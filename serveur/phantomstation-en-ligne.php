<?php
declare(strict_types=1);
/*
 * PhantomStation : combien de personnes ont le logiciel ouvert en ce moment.
 *
 * GET                                  -> {"en_ligne": 3, "total": 41}
 * POST {"id": "<32 chiffres hexa>"}    -> pareil, en comptant cette personne
 * POST {"id": "...", "fin": true}      -> pareil, en la retirant (logiciel fermé)
 *
 * « id » est tiré au hasard par le logiciel. Rien d'autre n'est gardé : ni nom, ni PC,
 * ni adresse. Les fichiers ne contiennent que des empreintes ; celle de l'adresse ne sert
 * qu'à empêcher de gonfler le compteur et change de sel chaque jour.
 */
const PHANTOM_DELAI = 100;          // sans nouvelles depuis ce nombre de secondes : plus en ligne
const PHANTOM_PAR_ADRESSE = 20;     // personnes en ligne, et nouvelles par jour, depuis une même adresse
const PHANTOM_MAXIMUM = 20000;      // personnes en ligne suivies

/** @return array{0:int,1:array<string,int|string>} code HTTP et réponse */
function phantom_en_ligne(string $dossier, string $methode, string $corps, string $adresse, int $maintenant): array
{
    $id = null;
    $fin = false;
    if ($methode === 'POST') {
        $recu = strlen($corps) <= 256 ? json_decode($corps, true) : null;
        if (!is_array($recu) || !is_string($recu['id'] ?? null) || !preg_match('/\A[0-9a-f]{32}\z/', $recu['id'])) {
            return [400, ['erreur' => 'Demande invalide.']];
        }
        $id = substr(hash('sha256', 'phantomstation:' . $recu['id']), 0, 16);
        $fin = ($recu['fin'] ?? false) === true;
    } elseif ($methode !== 'GET') {
        return [405, ['erreur' => 'Demande invalide.']];
    }
    if (!is_dir($dossier) && !@mkdir($dossier, 0750, true) && !is_dir($dossier)) {
        return [503, ['erreur' => 'Compteur indisponible.']];
    }
    $fichier = @fopen($dossier . '/en-ligne.json', 'c+');
    if (!$fichier || !flock($fichier, LOCK_EX)) {
        return [503, ['erreur' => 'Compteur indisponible.']];
    }
    try {
        $etat = json_decode((string) stream_get_contents($fichier), true);
        $jour = gmdate('Y-m-d', $maintenant);
        if (!is_array($etat) || !is_array($etat['la'] ?? null)) {
            $etat = ['la' => []];
        }
        if (($etat['jour'] ?? '') !== $jour) {
            $etat = ['jour' => $jour, 'sel' => bin2hex(random_bytes(16)), 'nouveaux' => [], 'la' => $etat['la']];
        }
        // Les clés sont préfixées : une empreinte faite seulement de chiffres deviendrait un nombre.
        $la = array_filter($etat['la'], static fn ($p) => is_array($p) && $p[0] > $maintenant - PHANTOM_DELAI && $p[0] <= $maintenant);
        $connus = $dossier . '/connus.txt';   // 16 caractères et un retour à la ligne par installation
        if ($id !== null) {
            $cle = 'p' . $id;
            $source = substr(hash('sha256', $etat['sel'] . $adresse), 0, 16);
            if ($fin) {
                unset($la[$cle]);
            } elseif (isset($la[$cle])) {
                $la[$cle] = [$maintenant, $source];
            } else {
                $meme = count(array_filter($la, static fn ($p) => $p[1] === $source));
                if ($meme < PHANTOM_PAR_ADRESSE && count($la) < PHANTOM_MAXIMUM) {
                    $deja = is_file($connus) && str_contains((string) file_get_contents($connus), $id . "\n");
                    $faits = $etat['nouveaux']['a' . $source] ?? 0;
                    if ($deja || $faits < PHANTOM_PAR_ADRESSE) {
                        $la[$cle] = [$maintenant, $source];
                        if (!$deja) {
                            file_put_contents($connus, $id . "\n", FILE_APPEND);
                            $etat['nouveaux']['a' . $source] = $faits + 1;
                        }
                    }
                }
            }
        }
        $etat['la'] = $la;
        rewind($fichier);
        ftruncate($fichier, 0);
        fwrite($fichier, json_encode($etat, JSON_THROW_ON_ERROR));
        fflush($fichier);
        clearstatcache(true, $connus);
        return [200, ['en_ligne' => count($la), 'total' => is_file($connus) ? intdiv((int) filesize($connus), 17) : 0]];
    } finally {
        flock($fichier, LOCK_UN);
        fclose($fichier);
    }
}

if (!defined('PHANTOM_SANS_REPONSE')) {
    [$code, $reponse] = phantom_en_ligne(
        getenv('PHANTOM_COMPTEUR') ?: dirname(__DIR__) . '/var/phantomstation-en-ligne',
        $_SERVER['REQUEST_METHOD'] ?? 'GET',
        (string) file_get_contents('php://input', false, null, 0, 300),
        $_SERVER['REMOTE_ADDR'] ?? '',
        time()
    );
    http_response_code($code);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode($reponse, JSON_UNESCAPED_UNICODE);
}
