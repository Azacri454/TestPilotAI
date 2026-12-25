# TestPilot AI | Validation GenHacks 2026

Campagne Windows du 19 décembre 2026. Les identifiants désignent des exécutions locales. Les captures, journaux, bases et fichiers JUnit restent dans les répertoires de travail ignorés par Git. Les applications de cette campagne sont des environnements de test contrôlés.

## Démarrage et démonstration

Depuis la racine du dépôt, dans PowerShell, utiliser les commandes suivantes si l'environnement existe déjà. Sur une machine neuve, suivre auparavant la section Windows du README pour installer le venv, les dépendances et Chromium.

```powershell
$env:TESTPILOT_PORT='8090'
$env:TESTPILOT_DEMO_PORT='18090'
$env:TESTPILOT_DATA=Join-Path $PWD '.testpilot\final-validation\labs-final'
$env:PLAYWRIGHT_BROWSERS_PATH=Join-Path $PWD '.browsers'
.\.venv\Scripts\python.exe -m testpilot.ui
```

Ouvrir http://127.0.0.1:8090. Ce profil de démonstration est séparé du profil habituel sur 8080. Si le serveur tourne déjà, ouvrir simplement la page. Sur une nouvelle machine, le profil commence sans historique. Les résultats se créent à chaque exécution.

Pour utiliser le moteur local déjà installé sur cette machine, ouvrir un autre PowerShell à la racine et lancer les commandes suivantes uniquement si Ollama ne tourne pas déjà.

```powershell
$env:OLLAMA_MODELS = Join-Path $PWD '.testpilot\ollama\models'
$env:OLLAMA_HOST = '127.0.0.1:11434'
.\.testpilot\ollama\ollama.exe serve
```

Sur une nouvelle installation, utiliser Ollama et un modèle local installé. Les poids et le serveur portable ne sont pas versionnés.

1. Dans Agent Workspace, cocher **Use an isolated Northstar demo fixture**, choisir 20 scénarios, 500 requêtes et 600 secondes. Laisser le modèle vide pour une démonstration déterministe ou entrer `qwen2.5:0.5b`. Lancer **Start mission**.
2. Ouvrir Test Cases puis Bug Center. Comparer les valeurs observées aux attentes et vérifier les captures avant et après rejeu. Refaire le test avec **Bug-free fixture** pour contrôler les faux positifs.
3. Dans Multi-User Lab, lancer deux sessions. Dans Chaos Lab, sélectionner les cinq conditions. Le bouton de chaque laboratoire crée une nouvelle instance locale. Dans Benchmark, utiliser la graine 7 et quatre scénarios par essai.
4. Dans Reports, télécharger JSON et HTML. Les liens locaux du HTML nécessitent les fichiers de preuve dans le même dossier. Le JSON contient le journal complet.
5. Pour une application autorisée, décocher la démo et entrer son URL. Garder Passive Inspection par défaut. En mode interactif, confirmer le périmètre et les interactions. En Functional Testing externe, enregistrer uniquement une origine de staging explicitement autorisée avec la clé administrateur dans Settings ou Agent Workspace. Confirmer à nouveau chaque mission. Aucun enregistrement automatique ni vérification de propriété n'a été ajouté.

## Audit par module

| Module | Fonctionnement observé | Défaut ou manque | Correction ou contrôle | Preuve d'exécution | Limite |
|---|---|---|---|---|---|
| Dashboard | Statistiques alimentées par SQLite, graphique des scénarios | Le compteur des vérifications omettait les scénarios spécialisés dans le résumé moteur | Inclusion des règles de démonstration, courses et pannes dans les compteurs de vérification | Northstar, 6 vérifications concluantes sur 6 dans la mission partielle 0f75e3f6 | Les totaux cumulent les sessions et les URL connues ne représentent pas toute l'application |
| Agent Workspace | Lancement, pause, reprise, arrêt, état des missions, captures | L'état final du modèle masquait les appels précédents. Le démarrage du navigateur héritait d'un délai trop bas | Compteurs des plans acceptés et replis. Minimum de 15 s pour le lancement de Chromium sous le délai global de mission | Pause avant la première décision puis reprise sur 0f75e3f6. Arrêt depuis NiceGUI et tests réseau | La pause intervient entre les lots. L'horloge continue |
| Test Cases | Priorité, durée, observations, logs | Attente absente et contrôles ignorés affichés comme non concluants | Colonne Expected et statut Skipped. Le détail des contrôles écartés reste dans Workspace | Deux onglets de référence testés sous Chromium, un défaut reproduit et aucun signal sur la variante correcte | Une attente peut être absente si le prérequis échoue |
| Bug Center | Confirmation par rejeu, étapes, images, résultats suspects séparés | Doublons possibles dans une observation, URL et logs peu visibles | Déduplication par signature, deux verdicts négatifs requis pour les observations, catégorie, URL et journaux des deux passages | Staging 7b14e28f, trois observations distinctes reproduites | Une observation reproductible ne prouve pas sa cause métier |
| Multi-User Lab | Deux contextes concurrents et lecture du résultat partagé | Des scénarios sans rapport pouvaient concurrencer la course | File limitée à la page d'entrée et aux tests concurrents | d1497b8d terminé, deux réservations pour une limite de une, rejeu indépendant | Fixture locale uniquement |
| Chaos Lab | Hors ligne, expiration, délai, HTTP 503, timeout et récupération | 4 expériences sur 5 dans le budget initial de 15 scénarios | File dédiée et refus des sélections vides | e62cc828 terminé, 5 expériences sur 5, 3 récupérations et 2 pertes d'état reproduites | Injection réservée à la fixture |
| Site Map | Liens et graphe Plotly | Le tableau distinguait seulement les visites | Ajout des vérifications concluantes et des observations confirmées ou suspectes par URL, traitement du graphe vide | Graphe rendu dans le parcours NiceGUI et test SPA avec quatre URL | Les changements sans URL sont détaillés dans le graphe d'états du Workspace |
| Benchmark | Essais sur instances neuves, graine et limites communes | Requêtes absentes du tableau | Colonne Requests et intitulé de couverture précisé | Six essais lancés par le bouton, session 497d54c7 | Une graine ne permet pas de conclure à un gain général |
| Reports | JSON, HTML, vidéos, captures locales | Le contexte et les limites de couverture étaient peu visibles | Identification démo ou site, synthèse du modèle, URL connues et hypothèses séparées | Téléchargement JSON automatisé, rapports HTML et PNG contrôlés | Les fichiers de preuve ne sont pas incorporés au HTML |
| Settings | Modèle, limites, approbations persistantes, révocation à chaud | Durée absente des réglages et écrasée dans Workspace | Durée persistée, refus des limites fractionnaires, défaut Smart Scan cohérent | Valeur 234 s et nom de modèle relus dans Workspace. Clé incorrecte et consentement manquant rejetés | Un changement de profil de scan remplace les limites par le préréglage |

## Comparaison à budget égal

Session 497d54c78d4a4cae9aa8843fde008803. Chaque essai a exécuté quatre scénarios et visité 5 des 7 URL connues. Même graine, mêmes plafonds, même oracle de rejeu et nouvelle fixture par essai. La consommation réelle inclut les rejeux.

| Stratégie | Défauts détectés sur la variante défectueuse | Requêtes | Secondes | Faux positifs sur la référence | Requêtes référence | Secondes référence |
|---|---:|---:|---:|---:|---:|---:|
| Aléatoire | 1 | 13 | 3,531 | 0 | 8 | 2,093 |
| Statique | 3 | 31 | 6,831 | 0 | 16 | 3,620 |
| Adaptative | 3 | 31 | 5,812 | 0 | 16 | 3,645 |

## Permissions, couverture et limites

Les tests de staging utilisent une application HTTP de test et un proxy local sous une origine de test distincte. Le trajet passe par le worker et les règles d'autorisation externes. Aucune cible Internet de tiers n'a été testée. Les validations DNS publiques, TLS d'un déploiement distant et permissions d'une vraie entreprise restent à vérifier sur un environnement fourni.

- Exécution 68c4fcb9, 2/2 URL, 12 scénarios dont 7 réussis, 2 échoués et 3 non concluants. Une observation unique confirmée, 13 GET et 13 PNG.
- Exécution 7b14e28f, 2/2 URL, 14 scénarios dont 6 réussis, 5 échoués et 3 non concluants. 9 contrôles concluants sur 12. Trois observations reproduites, largeur de 588 px sur 390 px, panneau encore masqué après expansion, état annoncé inchangé. 17 GET et 17 PNG. Seuls les deux documents autorisés ont été demandés au serveur.
- Les tests couvrent également une application documentaire, une SPA, des variantes indépendantes correctes et défectueuses, un formulaire fictif et des contrats explicites. Une tentative réseau interdite, un contrôle ambigu ou une authentification inaccessible ne constitue pas un défaut démontré.
- Les actions externes sont limitées aux interactions locales admissibles, avec blocage des appels après isolation. Les filtres impliquant des soumissions, les transactions réelles et les modifications de données sont exclus. Les contrats locaux et les contrôles numériques approuvés restent nécessaires pour certaines règles métier.

## Moteur et modèle

Le moteur crée les scénarios typés à partir des états, contrôles, liens et contrats observés. Le classement adaptatif conserve les composantes risque, historique, couverture et efficacité. Ollama reçoit les candidats et les observations récentes avec attentes et résultats. Ses propositions de règles numériques restent à approuver. Le modèle ne reçoit ni les drapeaux de défauts ni le pouvoir d'exécuter du code. La comparaison d'observations et le rejeu déterminent les résultats.

Le premier essai réel e2818f0b a accepté deux plans et exécuté un choix concordant. Le texte « stock » seul était insuffisant. Un filtre écarte désormais les hypothèses trop courtes et le moteur exige une référence à un échec récent. Sur 0f75e3f6, deux plans acceptés, zéro sélection concordante et une hypothèse non vérifiée. Sur a8e23a0b, un modèle inexistant a déclenché un repli déterministe et trois scénarios ont été exécutés. Les explications du petit modèle peuvent être imprécises. Ces mesures ne démontrent pas une génération autonome de règles métier fiables.

## Code et reproductibilité

Les changements de cette campagne touchent les fichiers suivants.

- `testpilot/engine.py`, `planner.py` et `interactions.py` pour la génération de tests, le périmètre des laboratoires, le suivi du modèle, les preuves de rejeu et la cohérence des panneaux d'onglets.
- `testpilot/controller.py` et `worker.py` pour le contrôle des laboratoires et les délais de démarrage.
- `testpilot/ui.py` et `report.py` pour la restitution, les réglages et la couverture.
- `tests/test_core.py`, `tests/test_interactions.py` et `tests/test_ui.py` pour les régressions. Aucun changement des défauts de référence, aucune nouvelle dépendance.

Estimation par lignes de source dans les modules Python du dépôt, interface NiceGUI incluse. Après exclusion des lignes vides et commentaires seuls, toute ligne touchée par une chaîne multiligne ou une chaîne correspondant aux motifs HTML, JavaScript ou CSS ci-dessous est comptée comme non Python. Ce décompte inclut donc aussi des lignes de texte et peut manquer des fragments courts. Les données produites et dépendances sont exclues. Aucun autre fichier source applicatif JS ou TS séparé n'a été trouvé dans les fichiers suivis ou non ignorés.

| Périmètre | Lignes comptées | Classées comme intégrées | Part Python estimée |
|---|---:|---:|---:|
| Application et frontend | 3 550 | 196 | 94,48 % |
| Application et tests | 4 977 | 304 | 93,89 % |

```python
import io,tokenize,re
from pathlib import Path
for base in ('testpilot','tests'):
 total=embedded=0
 for p in Path(base).glob('*.py'):
  src=p.read_text(encoding='utf8').splitlines()
  lines={i for i,line in enumerate(src,1) if line.strip() and not line.lstrip().startswith('#')}
  other=set()
  for t in tokenize.generate_tokens(io.StringIO('\n'.join(src)).readline):
   if t.type==tokenize.STRING and (t.end[0]>t.start[0] or re.search(r'=>|</?[a-zA-Z]+[ >]|document\.|window\.|[a-z-]+:\s*[^;]*;',t.string)):
    other.update(range(t.start[0],t.end[0]+1))
  total+=len(lines)
  embedded+=len(lines&other)
 print(base,total,embedded,100*(total-embedded)/total)
```

Pour reproduire les tests sous Windows, exécuter depuis la racine du projet.

```powershell
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD '.browsers'
.\.venv\Scripts\python.exe -m pytest -q --tb=short
.\.venv\Scripts\python.exe -m compileall -q testpilot tests
.\.venv\Scripts\python.exe -m pip check
```

## Résultats de bout en bout

Les fichiers locaux sous `.testpilot/final-validation/` comprennent les relevés `final-measurements.json`, les rapports des applications de staging sous `66f5a7d54a564af997db87c0772b0a43` et `c956a8eefc6942eea4a85386207529bb`, ainsi que les missions de l'interface sous `labs-final/evidence/<id>/`. Les données de staging reproduisent les deux exécutions plus haut. Aucune addition de défauts entre variantes ou rejeux.

| Environnement | Scénarios | URL visitées / connues | Résultats observés |
|---|---:|---:|---|
| Northstar défectueux 756152 | 18 | 8/8 | 11 réussites, 7 défauts reproduits, 114 requêtes, 60 % de récupération |
| Northstar référence 232780 | 18 | 8/8 | 18 réussites, 0 défaut, 45 requêtes, 100 % de récupération |
| Documentation 4bdb0b | 2 | 2/2 | 2 réussites |
| SPA d4b5cd | 4 | 4/4 | Routes dynamiques observées, 4 réussites |
| Application indépendante en mode interactif 459914 | 16 | 1/1 | 13 états et 15 transitions, aucune écriture |
| Même application en mode fonctionnel 409c75 | 16 | 1/1 | 13 états et 13 transitions, aucun défaut de référence |
| Variante défectueuse 3decae | 16 | 1/1 | 5 échecs de scénarios, 2 observations uniques sur dialogue et largeur |
| Deux autres variantes d'audit a752a6 et fe9be9 | 11 chacune | 10/11 chacune | 7 observations par variante sur images, ressources, JavaScript, accessibilité, HTTP et liens |

La mission NiceGUI avec Ollama `60b9e947ac4d47c58e6b5b0dafeaae38` a atteint la fin de la file après 18 scénarios en 106,229 s de temps moteur. Les 10 vérifications hors visites ont toutes produit un verdict. Le navigateur a visité 8/8 URL connues. Le rapport HTML téléchargé était identique octet par octet au fichier du worker. Les 25 PNG comprennent les deux images de chacun des sept défauts. Le rapport JSON donne les étapes, journaux et clés de scénarios.

| Comportement Northstar | Attendu | Observé | Capture et rejeu |
|---|---|---:|---|
| Réservation simultanée | Au plus 1 | 2 | case-2.png et replay-2.png |
| Conservation du panier après reconnexion | 1 | 0 | case-3.png et replay-3.png |
| Remise de 10 % sur 50 | 45 | 40 | case-4.png et replay-4.png |
| Récupération de session | 1 | 0 | case-5.png et replay-5.png |
| Quantité du panier | Au moins 0 | -1 | case-6.png et replay-6.png |
| Commande par panier | Au plus 1 | 2 | case-10.png et replay-10.png |
| Stock après commande | Au moins 0 | -1 | case-11.png et replay-11.png |

Cinq plans acceptés, quatre sélections concordantes, aucun repli et aucune règle numérique proposée. Le modèle a attribué une explication liée à la latence à un échec de remise. Elle est restée explicitement non vérifiée. Après cette observation, le filtre exige les valeurs attendue et constatée dans toute hypothèse portant sur une comparaison numérique. Cela ne suffit pas à garantir la pertinence sémantique. Les rapports historiques restent intacts.

Après le filtre, la mission NiceGUI `b6876395d2e14f5bb6a2dddfa8559381` a reproduit les sept observations en 98,805 s, 18 scénarios, 114 requêtes, 8/8 URL et 25 PNG. Les quatorze fichiers de capture des défauts et rejeux ont été contrôlés. Le téléchargement HTML était également identique au rapport original. Ollama a fourni cinq plans acceptés dont trois sélections concordantes, aucun repli, une hypothèse citant 45 et 40 et une règle proposée non approuvée. Le chemin et le sélecteur proposés par le modèle ne sont pas validés et cette règle n'a jamais été exécutée.

## Régressions

- Première campagne de développement, 42 succès et 2 échecs sur 44 en 488,59 s. Chromium a dépassé 3 s au démarrage d'un test de délai court. Une fermeture de connexion Windows 10054 a aussi déclenché une trace asyncio côté interface. Le délai de démarrage a été corrigé. La trace ne s'est pas reproduite lors des relances et sa disparition définitive n'est pas établie. Aucun filtre de journal n'a été ajouté.
- Suite intégrée étendue, 46 succès sur 46 en 443,52 s, fichier `final.xml`. Relance ciblée de la navigation après le changement du délai de lancement, 3 succès sur 3 en 31,33 s. Parcours onglets, interface et cœur, 24 succès sur 24 en 129,03 s.
- Après ajout du dernier test de cohérence numérique, 24 tests du cœur sur 24 en 1,66 s. Au total 47 tests distincts collectés et réussis sur ces exécutions, sans double comptage. Les 47 n'ont pas été exécutés ensemble sur la toute dernière révision.
- Compilation Python, vérification des dépendances et contrôle des espaces Git réussis. Avertissement de conversion LF vers CRLF pour PROGRESS.md.


