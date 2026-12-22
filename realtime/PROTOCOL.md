# Protocole du moteur temps réel

Ce document décrit le comportement actuellement implémenté dans `realtime/`.
Les messages sont des objets JSON contenant toujours `type` et `data`.

## Connexion et authentification

1. Obtenir un jeton auprès de l’API sur le port `8000` :

   ```http
   POST http://127.0.0.1:8000/api/auth/login
   Content-Type: application/x-www-form-urlencoded

   username=<nom_utilisateur>&password=<mot_de_passe>
   ```

   La réponse de connexion doit contenir `access_token`.
2. Ouvrir le WebSocket en passant ce jeton dans la query string :

   ```text
   ws://127.0.0.1:8002/ws?token=<access_token>
   ```

   Le navigateur ne fournit pas d’en-tête d’autorisation dans le flux utilisé
   ici; le moteur valide le jeton auprès de l’API.
3. En cas d’échec de validation, le serveur envoie
   `{"type":"error","data":{"reason":"authentication failed"}}`, puis ferme
   la connexion avec le code `4401`.

`4401` est le seul code de fermeture explicitement défini par le moteur.
Lorsqu’une nouvelle connexion du même joueur remplace l’ancienne, le manager
ferme l’ancienne connexion sans préciser de code applicatif. Les fermetures
réseau ou initiées par le client ne sont pas associées à un autre code fixe
dans ce code.

## Format général

Tous les messages applicatifs ont la forme :

```json
{"type":"...", "data":{}}
```

Le client doit envoyer des objets JSON. Un JSON mal formé produit un message
`error` avec `reason: "invalid JSON"`. Un message qui n’est pas un objet JSON
est ignoré.

## Messages envoyés par le client

| `type` | Format de `data` | Exemple | Réponses ou erreurs |
|---|---|---|---|
| `find_match` | `{"game_mode": "<mode>"}`. `game_mode` est facultatif; défaut : `speed_duel`. Valeurs acceptées : `speed_duel`, `bug_hunt`, `optimization`. | `{"type":"find_match","data":{"game_mode":"speed_duel"}}` | Répond `queued`, puis `match_found` si une paire est créée. `error` avec `already in match`, `unknown game_mode` ou `already in queue` selon le cas. |
| `cancel_queue` | Aucune donnée utilisée; envoyer `{}`. | `{"type":"cancel_queue","data":{}}` | Répond `queue_cancelled`, y compris si le joueur n’était pas dans la file. |
| `code_pulse` | `{"chars": <entier entre 0 et 100000 inclus>}`. Les booléens ne sont pas considérés comme des entiers valides. | `{"type":"code_pulse","data":{"chars":42}}` | Si le joueur n’a pas de salle, le message est ignoré silencieusement. Sinon, `error` avec `invalid chars` si `chars` est invalide. Les pulses trop rapprochés sont ignorés sans erreur. |
| `submit` | `{"code": "<texte non vide de 1 à 50000 caractères>"}`. Les chaînes uniquement composées d’espaces sont rejetées. | `{"type":"submit","data":{"code":"def two_sum(nums, target):\n    return [0, 1]"}}` | `error` avec `not in match`, `invalid code`, `match not running` ou `too many submissions`. Une soumission valide déclenche un `submit_result` privé. |
| `forfeit` | Aucune donnée utilisée; envoyer `{}`. | `{"type":"forfeit","data":{}}` | `error` avec `not in match` si le joueur n’a pas de salle. Un abandon est accepté pendant le compte à rebours comme pendant le match : celui qui abandonne perd, son adversaire gagne et le match se termine avec `reason: "forfeit"`. Après la fin, l’abandon ne fait rien. |
| `test_result` | Non prévu. | — | Le résultat des tests est déjà renvoyé par la soumission, dans le message `submit_result`. |

Pour les autres types non gérés, le serveur répond également
`error` avec `reason: "unhandled: <type>"`.

## Messages envoyés par le serveur

| `type` | Format exact de `data` | Exemple | Quand il est envoyé |
|---|---|---|---|
| `connected` | `{"username": string, "elo": int, "rank_tier": string}` | `{"type":"connected","data":{"username":"Jeremie_Boyoma","elo":1000,"rank_tier":"Bronze"}}` | Après validation du jeton et enregistrement de la connexion. |
| `queued` | `{"game_mode": string, "queue_size": int}` | `{"type":"queued","data":{"game_mode":"speed_duel","queue_size":1}}` | Après ajout du joueur à la file. |
| `queue_cancelled` | `{}` | `{"type":"queue_cancelled","data":{}}` | Après réception de `cancel_queue`. |
| `match_found` | `{"match_id": int, "game_mode": string, "duration_seconds": int, "opponent": {"username": string, "elo": int}, "problem": object}` | Voir l’exemple JSON complet ci-dessous. | Envoyé aux deux joueurs appariés. `problem` est transmis tel quel depuis la réponse de l’API des problèmes; l’exemple ci-dessous reprend les sous-champs observés dans les sorties de test, mais le moteur temps réel ne définit pas leur schéma. |
| `countdown` | `{"match_id": int, "seconds": int}` | `{"type":"countdown","data":{"match_id":12,"seconds":3}}` | Une fois par seconde pendant le compte à rebours : `3`, `2`, puis `1`. |
| `match_start` | `{"match_id": int, "duration_seconds": int}` | `{"type":"match_start","data":{"match_id":12,"duration_seconds":20}}` | Au démarrage du chronomètre, après le compte à rebours. |
| `tick` | `{"match_id": int, "remaining": int}` | `{"type":"tick","data":{"match_id":12,"remaining":20}}` | Envoyé environ une fois par seconde tant que le match n’est pas terminé. `remaining` est arrondi vers le haut. |
| `opponent_progress` | `{"match_id": int, "chars": int}` | `{"type":"opponent_progress","data":{"match_id":12,"chars":42}}` | Envoyé uniquement à l’adversaire quand un `code_pulse` valide est relayé pendant le match. |
| `opponent_connection_lost` | `{"match_id": int, "seconds": int}` | `{"type":"opponent_connection_lost","data":{"match_id":12,"seconds":10}}` | Envoyé à l’adversaire lors d’une déconnexion; `seconds` indique le délai de grâce restant pour que le joueur revienne. |
| `opponent_reconnected` | `{"match_id": int}` | `{"type":"opponent_reconnected","data":{"match_id":12}}` | Envoyé à l’adversaire lorsque le joueur revient avant la fin du délai de grâce. |
| `reconnected` | `{"match_id": int, "remaining": int}` | `{"type":"reconnected","data":{"match_id":12,"remaining":8}}` | Envoyé au joueur qui revient, avec le temps restant courant (arrondi vers le haut). |
| `submit_result` | `{"match_id": int, "verdict": string, "passed": int, "total": int, "message": string}` | `{"type":"submit_result","data":{"match_id":12,"verdict":"wrong_answer","passed":0,"total":2,"message":"Wrong answer"}}` | Envoyé uniquement au joueur qui a soumis, après réponse du juge. Verdicts prévus : `accepted`, `wrong_answer`, `compile_error`, `runtime_error`, `time_limit_exceeded`, `memory_limit_exceeded`, `output_limit_exceeded`, `internal_error`. Si le juge est indisponible : `internal_error`, `passed: 0`, `total: 0`, `message: "judge unavailable"`. |
| `opponent_result` | `{"match_id": int, "passed": int, "total": int}` | `{"type":"opponent_result","data":{"match_id":12,"passed":1,"total":2}}` | Envoyé à l’adversaire après une soumission jugée, sans le code. |
| `match_end` | `{"match_id": int, "reason": string, "winner"?: string, "optimization_results"?: {"<username>": {"runtime_ms": number|null, "memory_kb": number|null}}}` | En mode standard : `{"type":"match_end","data":{"match_id":12,"reason":"solved","winner":"Jeremie_Boyoma"}}`. En optimization : `{"type":"match_end","data":{"match_id":12,"reason":"solved","winner":"Louu_Mutumbi","optimization_results":{"Jeremie_Boyoma":{"runtime_ms":25,"memory_kb":300},"Louu_Mutumbi":{"runtime_ms":12,"memory_kb":700}}}}` | Envoyé aux deux joueurs quand le match se termine. En mode `optimization`, `optimization_results` contient une entrée par joueur; les métriques sont `null` si ce joueur n’a pas eu de soumission acceptée. À expiration, `reason` reste `timeout`; `winner` peut être présent si un seul joueur a une solution acceptée. |
| `error` | `{"reason": string}` | `{"type":"error","data":{"reason":"invalid code"}}` | Exemples de raisons : `authentication failed`, `invalid JSON`, `already in match`, `unknown game_mode`, `already in queue`, `not in match`, `invalid chars`, `invalid code`, `match not running`, `too many submissions`, `unhandled: <type>` et `match creation failed: <détail API>`. |

Pour `submit_result`, le moteur n’envoie pas le texte de la réponse brute du
sandbox. Il utilise des messages génériques par verdict afin de ne pas exposer
les détails des tests cachés.

Exemple complet de `match_found` avec le problème observé dans les sorties de
test :

```json
{
  "type": "match_found",
  "data": {
    "match_id": 12,
    "game_mode": "speed_duel",
    "duration_seconds": 20,
    "opponent": {
      "username": "Louu_Mutumbi",
      "elo": 1000
    },
    "problem": {
      "id": 1,
      "slug": "two-sum",
      "title": "Two Sum",
      "description": "Given a list of integers `nums` and an integer `target`, return the indices of the two numbers that add up to `target`.\n\nExactly one valid pair exists, and you may not use the same element twice. Return the two indices in increasing order.\n\nExample: nums = [2, 7, 11, 15], target = 9  ->  [0, 1]",
      "difficulty": "Easy",
      "game_mode": "speed_duel",
      "function_name": "two_sum",
      "starter_code": "def two_sum(nums, target):\n    # Write your solution here\n    pass\n",
      "time_limit_ms": 2000,
      "memory_limit_mb": 128,
      "visible_tests": [
        {
          "input": [[2, 7, 11, 15], 9],
          "expected": [0, 1]
        },
        {
          "input": [[3, 2, 4], 6],
          "expected": [1, 2]
        }
      ]
    }
  }
}
```

Les autres exemples de la table sont des messages reçus ou acceptés par le
moteur; les valeurs du problème ci-dessus sont un exemple observé, pas une
garantie que l’API renverra toujours le même problème.

## Raisons de fin et gagnant

Les raisons émises par le code actuel sont :

| `reason` | Sens | `winner` |
|---|---|---|
| `timeout` | Le chronomètre est arrivé à zéro. | Absent en modes standards et si aucun joueur n’a accepté en mode optimization; en optimization, le seul joueur avec une solution acceptée gagne. |
| `opponent_disconnected` | Un joueur ne s’est pas reconnecté avant la fin du délai de grâce (`grace_period_seconds`, 10 secondes par défaut). Le chronomètre du match continue pendant l’interruption. | L’adversaire du joueur déconnecté. |
| `forfeit` | Un joueur a abandonné pendant le compte à rebours ou le match. | L’autre joueur. |
| `solved` | Une soumission a été acceptée avant toute autre fin du match; en mode optimization, les deux joueurs ont soumis une solution acceptée. | Modes standards : premier joueur accepté. Optimization : temps le plus faible, puis mémoire la plus faible, puis première solution acceptée en cas d’égalité parfaite. |
| `error` | La tâche de salle a rencontré une exception. | Absent. |

Le client ne doit donc pas supposer que `winner` est toujours présent.

## Déroulement d’un duel

1. **Connexion** : obtenir `access_token`, puis ouvrir le WebSocket. Attendre
   `connected`; si une erreur d’authentification survient, traiter `error` et la
   fermeture `4401`.
2. **Recherche** : envoyer `find_match` avec un mode accepté. Attendre `queued`.
   Si une erreur arrive, afficher son `reason` et ne pas supposer qu’un match
   existe.
3. **Appariement** : attendre `match_found`. Conserver `match_id`, `problem`,
   `game_mode` et `duration_seconds` pour l’interface du duel.
4. **Compte à rebours** : afficher les messages `countdown` (3, 2, 1).
5. **Début du match** : à `match_start`, démarrer l’interface et le chronomètre
   local si nécessaire. Les `tick` du serveur font autorité pour le temps
   restant.
6. **Progression** : pendant le match, le client peut envoyer des `code_pulse`
   avec le nombre de caractères courant. L’adversaire reçoit seulement
   `opponent_progress`, jamais le code.
7. **Soumission** : envoyer `submit` avec le code complet. La requête est traitée
   en tâche asynchrone; continuer à lire le WebSocket. Le soumetteur reçoit
   `submit_result`. Dans les modes standards, le premier verdict `accepted`
   termine le match avec `reason: "solved"`. En mode `optimization`, le client
   doit attendre les deux solutions acceptées ou la fin du chronomètre; le
   résultat comparatif est fourni dans `match_end.optimization_results`.
8. **Autres fins possibles** : `forfeit`, déconnexion de l’adversaire, timeout
   ou erreur de la salle peuvent aussi produire `match_end`.
9. **Fin** : à `match_end`, arrêter l’interface du match et ne plus envoyer de
   progression ou de soumission pour cette salle.

## Règles et limites

- Le serveur ne relaie jamais le code d’un joueur à l’adversaire; `code_pulse`
  ne contient que `chars`.
- Les tests cachés et leur détail ne sont pas transmis aux clients. L’objet
  `problem` est obtenu via l’API des problèmes, décrite dans le code client
  comme ne contenant que les tests visibles.
- `code_pulse` : au plus un relais par joueur toutes les `0,5` seconde. Les
  pulses trop rapides sont ignorés silencieusement.
- `submit` : une soumission en cours maximum par joueur et une nouvelle
  soumission au plus toutes les `2` secondes. Une tentative trop rapide produit
  `error` avec `reason: "too many submissions"`.
- `submit` accepte au maximum `50000` caractères et rejette le texte vide ou
  composé uniquement d’espaces.
- Les valeurs acceptées pour `code_pulse.chars` vont de `0` à `100000` inclus.
- Le compte à rebours dure `3` secondes. La durée du match par défaut est
  `MATCH_DURATION_SECONDS=20`; une valeur configurée dans l’environnement peut
  la remplacer.
- Modes actuellement acceptés : `speed_duel`, `bug_hunt`, `optimization`.
- En mode `optimization`, une solution acceptée est enregistrée avec
  `runtime_ms` et `memory_kb` fournis par le sandbox. Une meilleure soumission
  acceptée remplace la précédente pour ce joueur. Le match se termine dès que
  les deux joueurs ont une solution acceptée, ou à l’expiration du chronomètre.
  Le runtime le plus faible gagne, puis la mémoire la plus faible; en cas
  d’égalité parfaite, la première solution acceptée gagne. À l’expiration, un
  unique joueur ayant une solution acceptée gagne avec `reason: "timeout"`; si
  aucun n’a de solution acceptée, il n’y a pas de `winner`.
- Le matchmaking apparie uniquement des joueurs du même mode. La fenêtre Elo
  commence à 100 points, augmente de 25 points par seconde d’attente et est
  plafonnée à 800 points.

## Lancement et tests locaux

Les commandes ci-dessous sont à lancer depuis `realtime/`, dans des terminaux
distincts. L’API backend sur le port `8000` doit être lancée séparément.

1. Lancer le faux sandbox local sur le port `8001` :

   ```powershell
   python -m uvicorn fake_sandbox:app --host 127.0.0.1 --port 8001
   ```

   Ce faux service vérifie `X-Internal-Key` et ne lance pas le code soumis.
2. Lancer le moteur sur le port `8002` :

   ```powershell
   python -m uvicorn main:app --host 127.0.0.1 --port 8002
   ```

3. Ouvrir `test_client.html` dans un navigateur, coller un jeton obtenu auprès
   de l’API, puis connecter le WebSocket. Les boutons permettent de rechercher
   un match, simuler une progression, soumettre du code, abandonner ou se
   déconnecter.
4. Pour les tests automatisés, fournir les mots de passe dans l’environnement,
   sans les enregistrer dans ce fichier :

   ```powershell
   $env:REALTIME_TEST_JEREMIE_PASSWORD = "<mot-de-passe-de-test>"
   $env:REALTIME_TEST_LOUU_PASSWORD = "<mot-de-passe-de-test>"
   python test_disconnect.py
   python test_forfeit.py
   python test_pulse.py
   python test_submit.py
   python test_optimization.py
   ```

   `test_submit.py` et `test_optimization.py` ont besoin du faux sandbox actif
   sur le port `8001`. Tous les tests ont besoin du moteur et de l’API actifs sur
   leurs ports habituels. Le test d’optimisation attend la durée réelle du match
   dans son scénario avec une seule solution acceptée.
