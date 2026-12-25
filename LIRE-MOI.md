# TestPilot AI | Windows x64

1. Extraire tout le ZIP dans un chemin court, par exemple C:\TP.
2. Ouvrir le dossier TestPilotAI et double-cliquer sur DEMARRER.cmd.
3. Attendre le message NiceGUI ready puis ouvrir http://127.0.0.1:8080/ dans le navigateur.
4. Choisir New mission puis Run Hackathon Demo pour lancer les sept capacit?s sur Northstar.
5. Garder le terminal ouvert pendant les tests. Ctrl+C pour arr?ter.

Aucune installation Python, pip, Chromium ou Ollama n?cessaire. Le planificateur d?terministe est actif par d?faut.
Les ports locaux 8080 et 8081 doivent ?tre libres. Garder les dossiers runtime et .browsers ? c?t? du code.
Le dossier Exemples contient de vrais rapports et enregistrements de d?monstrations locales avec d?fauts simul?s.
La base de donn?es est cr??e au premier lancement. Les anciennes sessions priv?es, autorisations, cl?s et mod?les Ollama ne sont pas transf?r?s.

## Pour continuer le d?veloppement

Ouvrir le dossier TestPilotAI dans VS Code. Choisir runtime\python.exe comme interpr?teur.
Modifier le code dans testpilot, puis red?marrer le lanceur. Voir README.md et docs/USER_GUIDE.md.
La proc?dure d'installation du README concerne une installation manuelle depuis les sources.
Pour lancer les tests depuis PowerShell dans le dossier TestPilotAI

    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PWD '.browsers'
    .\runtime\python.exe -m pytest -q

Ne pas ajouter runtime, .browsers, Exemples ou .testpilot aux commits.
