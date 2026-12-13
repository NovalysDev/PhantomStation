<?php
declare(strict_types=1);
/* php essai.php : vérifie le compteur avec une horloge et des adresses inventées. */
const PHANTOM_SANS_REPONSE = true;
require __DIR__ . '/phantomstation-en-ligne.php';
$d = sys_get_temp_dir() . '/phantom-compteur-' . bin2hex(random_bytes(6));
$t = 1800000000; $fautes = 0; $faits = 0;
function voir(string $quoi, array $r, int $code, ?int $la = null, ?int $total = null): void {
    global $fautes, $faits; $faits++;
    $ok = $r[0] === $code && ($la === null || ($r[1]['en_ligne'] === $la && $r[1]['total'] === $total));
    if (!$ok) { $fautes++; echo "FAUTE $quoi : ", json_encode($r), "\n"; }
}
$id = static fn (int $n) => md5('essai' . $n);
$post = static function (int $n, string $ip = '1.1.1.1', bool $fin = false) use ($d, $id, &$t) {
    return phantom_en_ligne($d, 'POST', json_encode(['id' => $id($n)] + ($fin ? ['fin' => true] : [])), $ip, $t);
};
$get = static function () use ($d, &$t) { return phantom_en_ligne($d, 'GET', '', '9.9.9.9', $t); };
voir('vide', $get(), 200, 0, 0);
voir('une personne', $post(1), 200, 1, 1);
voir('la meme', $post(1), 200, 1, 1);
voir('une autre', $post(2, '2.2.2.2'), 200, 2, 2);
voir('lire ne compte pas', $get(), 200, 2, 2);
$t += 60; voir('la premiere repond', $post(1), 200, 2, 2);
$t += 50; voir('la seconde est partie sans le dire', $get(), 200, 1, 2);
voir('elle revient', $post(2, '2.2.2.2'), 200, 2, 2);
voir('elle ferme', $post(2, '2.2.2.2', true), 200, 1, 2);
voir('elle ferme deux fois', $post(2, '2.2.2.2', true), 200, 1, 2);
$t += 1000; voir('plus personne', $get(), 200, 0, 2);
foreach (['', '{}', '[]', '{"id":5}', '{"id":"abc"}', '{"id":"' . strtoupper($id(1)) . '"}', '{"id":"' . $id(1) . "\\n\"}", '{"id":"' . $id(1) . '","x":"' . str_repeat('a', 300) . '"}'] as $k => $corps)
    voir('refus ' . $k, phantom_en_ligne($d, 'POST', $corps, '1.1.1.1', $t), 400);
voir('methode', phantom_en_ligne($d, 'DELETE', '', '1.1.1.1', $t), 405);
voir('rien n a change', $get(), 200, 0, 2);
for ($n = 10; $n < 60; $n++) $r = $post($n, '3.3.3.3');
voir('une adresse ne gonfle pas le compteur', $r, 200, 20, 22);
$t += 1000; for ($n = 100; $n < 160; $n++) $r = $post($n, '3.3.3.3');
voir('ni le total du jour', $r, 200, 0, 22);
voir('une installation connue passe quand meme', $post(10, '3.3.3.3'), 200, 1, 22);
$t += 86400; voir('le lendemain', $post(200, '3.3.3.3'), 200, 1, 23);
$contenu = file_get_contents("$d/en-ligne.json") . file_get_contents("$d/connus.txt");
voir('aucune adresse ni identifiant garde', [str_contains($contenu, '3.3.3.3') || str_contains($contenu, $id(200)) ? 500 : 200, []], 200);
file_put_contents("$d/en-ligne.json", '{abime'); voir('fichier abime', $post(1), 200, 1, 23);
file_put_contents("$d/en-ligne.json", '{"la":{"p1":5,"p2":[99999999999,"x"]}}'); voir('valeurs fausses', $get(), 200, 0, 23);
voir('dossier impossible', phantom_en_ligne("$d/connus.txt/non", 'GET', '', '', $t), 503);
array_map('unlink', ["$d/en-ligne.json", "$d/connus.txt"]); rmdir($d);
echo "$faits essais, $fautes fautes\n"; exit($fautes ? 1 : 0);
