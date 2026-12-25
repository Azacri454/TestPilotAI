# Validation réseau et exploration générique — 19 décembre 2026

## Diagnostic vérifié

Les missions 92fbe990 et bfd74ad3 avaient un budget de 49 scénarios et 500 requêtes. Leur journal SQLite indique une tentative, zéro visite et `Route.fetch: connect EACCES` sur le port 443. Les fichiers worker.log ne décrivaient pas cette exception traitée. Les anciens rapports ERR_FAILED seuls ne permettaient pas de reconstituer la panne.

1. Le DNS a renvoyé une adresse IPv4. WinHTTP indiquait un accès direct, sans proxy configuré.
2. Dans la session restreinte, APIRequestContext de Playwright, lancé indépendamment du moteur, a reçu EACCES sur les deux adresses résolues. Le refus intervient pendant la connexion TCP, avant le certificat, la réponse HTTP et l’exploration du DOM.
3. Dans la session réseau autorisée, la même API sans redirection automatique a reçu HTTP 404 et le navigateur TestPilot inchangé HTTP 200. Ces deux clients ont reçu des réponses différentes. L’essai démontre que la connexion sortante est possible dans cette session. Il ne permet pas de déduire la raison du 404.
4. Sur un serveur local contrôlé, Chromium sans TestPilot a suivi une redirection relative et trouvé le lien attendu. Le worker a ensuite vérifié la même navigation en conservant les contrôles sur chaque saut.
5. Deux autres origines ont renvoyé 200 avant un délai DOM de cinq secondes. Les journaux indiquaient des échecs sur des scripts et une feuille de style. Un document HTTP reçu ne suffit pas à prouver que la page est utilisable.

## Modifications de cette intervention

- **Exécution Windows et README.md** — serveur relancé sur 127.0.0.1:8080 dans une session autorisée, démo sur 18081. Les processus héritent des permissions de cette session. Le programme ne s’accorde aucune permission. Les contrôles d’origine, TLS et les restrictions passives restent actifs.
- **testpilot/browser.py et execution.py** — séparent la réception du document de l’attente DOM. En cas de délai DOM, une page visible permet un inventaire et une capture partiels. Le moteur n’exécute pas les contrôles de cette interface instable et suspend l’audit des ressources pour cette observation. Les erreurs de transport de sous-ressources sont distinguées des statuts HTTP.
- **testpilot/engine.py et worker.py** — une réponse initiale seule ne valide plus la visite. Les statuts distinguent complete, partial, error, timed_out, inconclusive et stopped. Un budget épuisé avec des scénarios en attente donne partial. Une entrée refusée par un contrôle d’accès est non concluante. Le délai global reste prioritaire. Le worker conserve une connexion ouverte pour limiter les fermetures répétées du journal WAL.
- **testpilot/model.py et ui.py** — délai des opérations de navigateur passé de 5 à 12 secondes. La valeur enregistrée localement a été mise à jour et vérifiée depuis Settings. Les autres paramètres ont été préservés. NiceGUI masque la valeur décimale native et affiche un pourcentage qualifié. Une exploration sans page exploitable ne présente pas l’absence de résultat comme un contrôle de qualité.
- **testpilot/store.py** — index partiel sur les bilans pour les consultations de l’historique.
- **tests/test_navigation.py et tests/test_ui.py** — comparaison Chromium, accès refusé, perte de connexion, redirections, cas de délai avant et après réception du document, contrôle des PNG, résultats partiels et pourcentages.
- Les modifications antérieures de **testpilot/navigation.py** et **testpilot/report.py** restent intégrées. Les preuves locales, la base et les enregistrements restent hors du dépôt.

## Missions réelles contrôlées

Trois missions de lecture passive ont été exécutées via Controller et le worker de production sur les origines autorisées dans les missions antérieures. Chaque budget était de 3 scénarios, 120 tentatives et 90 secondes, avec la vidéo désactivée. Les scénarios principaux ont tous reçu HTTP 200. Les durées incluent le démarrage jusqu’à l’événement finish. Les PNG de réexécution sont ajoutés aux captures des scénarios principaux.

| Environnement | Identifiant local | URL découvertes | Visitées | Tentatives | PNG | Durée | Statut |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Origine des missions à 49 scénarios | 5758255605624ccc99640a874bc40156 | 101 | 3 | 58 | 3 | 24,277 s | partial |
| Site de test multipage | 97966ed07b5248348d6861ddb7dd6e2a | 45 | 3 | 70 | 5 | 40,540 s | partial |
| Interface dynamique | 7a30fdb20ffc4338a379cee3f70e42be | 39 | 3 | 32 | 6 | 33,911 s | partial |

Les résultats ont été vérifiés dans chaque report.json par identifiant. Les trois répertoires contiennent 14 PNG, dont 5 de réexécution. Les constats reproduits comprennent deux images HTTP 404 et huit observations d’accessibilité. Les contrôles automatisés d’accessibilité demandent une revue humaine. Les sites de démonstration peuvent présenter certains défauts intentionnellement.

Une autre mission enregistrée sur la première origine (fc7fc9fb54644ce89a5b64ea5e1f707a) a exploré 14 pages, découvert 355 URL et produit 14 captures pour 283 tentatives. Une première vérification d’interface, fondée sur la dernière mission, a sélectionné cette exécution concurrente par erreur. Les chiffres du tableau proviennent uniquement des identifiants rendus par Controller.

Les preuves sont consultables sous `.testpilot/evidence/<identifiant>/`. Une vérification de l’application active a affiché un PNG de largeur naturelle 1000 pixels et le pourcentage du budget consommé.

## Limites et reproductibilité

Les contrôles de politique peuvent exclure des ressources externes nécessaires au rendu. Les liens à paramètres restent exclus de la découverte automatique. Le mode passif ne clique pas sur des contrôles opaques et ne soumet pas de formulaire. Une URL découverte ne constitue pas une visite. Le résultat partial ne couvre pas toutes les fonctions. Une panne de transport sans document visible ne produit pas de capture fictive.

Une exécution intermédiaire a dépassé le délai pendant les écritures et la finalisation, avec 147,82 s jusqu’à finish pour 60 s configurées. La limite d’exploration ne garantit pas une durée murale stricte pour les opérations bloquantes et la clôture des fichiers. Les trois essais finaux sont restés sous leur budget.

Pour reproduire les tests isolés sous Windows depuis le dépôt, avec l’environnement du README installé, utiliser les commandes suivantes.

~~~powershell
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD '.browsers'
.\.venv\Scripts\python.exe -m pytest -q --tb=short -ra
~~~

## Résultats automatisés

Le premier passage durant les modifications a validé 37 tests en 646,67 s. Les trois tests ciblés de navigation et de statut ont réussi en 45,08 s. La suite complète sur la version finale a validé 37 tests sur 37 en 407,07 s. Elle comprend les pages classiques, les SPA, les contrôles de périmètre, les scénarios de référence et avec défauts, les études de concurrence et de récupération, les comparaisons de stratégies, les vues NiceGUI et les téléchargements.

La compilation Python et pip check ont réussi. Git diff --check ne signale pas d’erreur d’espacement. La proportion estimée de Python est de 95,97 % dans l’application et 96,03 % en incluant les tests, en comptant séparément les blocs de balisage, scripts et styles multilignes détectés dans les sources. Aucune dépendance ajoutée.
