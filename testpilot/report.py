"""Portable session reports with local evidence links."""

from .presentation import benchmark_summary, comparison, describe, document_coverage, record

import html
import json
import re
from pathlib import Path


def result_document(store, run):
    session = next(row for row in store.runs() if row["id"] == run)
    events = store.events(run)
    document = {"session": session, "events": events}
    selected = session["config"].get("capabilities")
    if selected:
        from .mission import LABELS, per_capability
        if not isinstance(selected, list) or any(not isinstance(k, str) or k not in LABELS for k in selected):
            return document
        groups = {}
        for event in events:
            groups.setdefault(event["kind"], []).append(event["data"])
        document["capabilities"] = list(per_capability(selected, groups, session["status"]))
    return document


def planning_summary(summary):
    ai = summary.get("ai")
    if ai is None:
        return summary.get("mode", "Unknown")
    mode = "AI assisted" if ai["accepted"] else "Deterministic"
    return (f"{mode} | {ai['accepted']} accepted plans, {ai['selected']} matching selections, "
            f"{ai['fallbacks']} fallbacks, {ai['suggested_rules']} proposed rules, "
            f"{ai['hypotheses']} unverified hypotheses")


def page_results(nodes, results, bugs):
    checks, blocked, skipped, inaccessible = {}, set(), {}, set()
    for row in results:
        case = row["scenario"]
        url = row.get("document_url") or case["url"]
        if row.get("interaction_status") == "skipped":
            skipped[url] = skipped.get(url, 0) + 1
            continue
        if case["kind"] == "visit":
            if row.get("restricted") or row.get("passed") is False:
                inaccessible.add(url)
            if row.get("passed") is None or row.get("restricted"):
                blocked.add(url)
        elif row.get("passed") is not None:
            checks[url] = checks.get(url, 0) + 1
    for node in nodes:
        url = node["url"]
        status = ("Inaccessible" if url in inaccessible else "Skipped" if skipped.get(url) and not checks.get(url) else
                  "Inaccessible or inconclusive" if url in blocked else
                  "Tested" if checks.get(url) else "Visited" if node["visited"] else "Discovered")
        related = [bug for bug in bugs if url in (bug["url"], bug.get("target"))]
        yield {**node, "stage": status, "skipped": skipped.get(url, 0), "checks": checks.get(url, 0),
               "confirmed": sum(bool(b["confirmed"]) for b in related),
               "suspected": sum(not b["confirmed"] for b in related)}


REPORT_STYLE = """
.tp-report{width:100%;font:16px/1.6 system-ui,sans-serif;color:#e2eaf5;overflow-wrap:anywhere}
.tp-report h1{font-size:28px;font-weight:750;line-height:1.25;margin:12px 0}
.tp-report h2{font-size:21px;font-weight:700;line-height:1.4;margin:28px 0 12px}
.tp-report h3{font-size:18px;font-weight:650;line-height:1.4;margin:8px 0}
.tp-report p{margin:8px 0}.tp-report ol{list-style:decimal;padding-left:28px}
.tp-report small,.tp-report summary,.tp-report a{color:#91d8f7}
.tp-report summary{cursor:pointer;font-weight:650;padding:10px 0}
.tp-report article,.tp-report header{padding:18px;background:#162338;border:1px solid #354762;border-radius:12px;margin:12px 0}
.tp-report article{border-left:4px solid #fbad72}
.tp-report .gridstats{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin:18px 0}
.tp-report .gridstats div{background:#182a40;border-radius:10px;padding:12px}
.tp-report .gridstats b{display:block;font-size:26px;color:#81dfc9}
.tp-report .scroll{overflow:auto}.tp-report table{border-collapse:collapse;width:100%;font-size:14px}
.tp-report th,.tp-report td{padding:9px;text-align:left;border-bottom:1px solid #41516a;vertical-align:top;min-width:90px}
.tp-report th{color:#9ec6f4}.tp-report video{width:100%;max-width:740px;display:block;margin:8px 0}
.tp-report a{display:inline-block;margin:4px 14px 4px 0;text-decoration:underline}
@media print{.tp-report,.tp-report *{color:#111!important;background:white!important}
.tp-report video{display:none}.tp-report article{break-inside:avoid}.tp-report .scroll{overflow:visible}}
"""


def esc(value):
    return html.escape(str(value if value is not None else "—"), quote=True)


def report_table(columns, rows):
    headings = "".join(f"<th>{esc(col)}</th>" for col in columns)
    body = "".join("<tr>" + "".join(f"<td>{esc(v)}</td>" for v in row) + "</tr>" for row in rows)
    return f'<div class="scroll"><table><thead><tr>{headings}</tr></thead><tbody>{body}</tbody></table></div>'


def bug_files(bug, evidence, directory):
    """Join recordings via the exact screenshot event, phase and scenario label."""
    def available(name, extension):
        return (isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9_@.-]+", name)
                and name.endswith(extension) and (directory / name).is_file()
                and (directory / name).resolve().parent == directory.resolve()
                and (directory / name).stat().st_size > 0)

    scoped = [item for item in evidence if item.get("phase") == bug.get("phase")]
    for field, caption in (("screenshot", "Observation"), ("replay_screenshot", "Reproduction")):
        shot = bug.get(field)
        if not shot:
            continue
        matches = [r for r in scoped if r.get("file") == shot and r.get("type") == "screenshot"]
        if len(matches) != 1:
            continue
        label = matches[0].get("scenario")
        if not label:
            continue
        videos = [r["file"] for r in scoped if r.get("scenario") == label and r.get("type") == "video"
                  and available(r.get("file"), ".webm")]
        yield caption, shot if available(shot, ".png") else None, videos[0] if len(videos) == 1 else None


def describe_cases(cases):
    from collections import Counter

    counts = Counter(c.get("scenario", {}).get("kind") for c in cases)
    actions = {"visit": "inspecté des pages et vérifié leurs réponses HTTP",
               "interaction": "évalué les changements d’état des commandes de l’interface",
               "form_check": "testé la validation des champs sans soumettre de formulaire",
               "layout_check": "mesuré le débordement de la page sur un écran de 390 px",
               "workflow": "suivi les parcours autorisés et comparé leur résultat à la consigne",
               "rule": "comparé les valeurs affichées aux règles approuvées",
               "fixture_rule": "vérifié les règles métier de la démonstration",
               "multi": "comparé les résultats de plusieurs sessions indépendantes",
               "chaos": "évalué la récupération après des perturbations simulées"}
    return "".join(f"<li>Le moteur a {label} ({counts[key]} tentative{'s' if counts[key] > 1 else ''}).</li>"
                   for key, label in actions.items() if counts[key])


def render_report(document, directory, *, inline=False, standalone=False, printing=False):
    from .mission import primary_graph
    session = document["session"]
    config = session["config"]
    groups = {}
    cases = []
    for event in document["events"]:
        kind, data = event["kind"], event["data"]
        record(groups, event)
        data = groups[kind][-1]
        if kind in {"result", "trial_result"}:
            cases.append(data)
    summary = groups.get("summary", [{}])[-1]
    finish = groups.get("finish", [{}])[-1]
    bugs = groups.get("bug", [])
    if config.get("benchmark"):
        bugs = []
    confirmed = sum(bool(b.get("confirmed")) for b in bugs)
    status = session["status"]
    state = {"complete": "Terminée", "partial": "Partielle", "stopped": "Arrêtée", "timed_out": "Délai dépassé",
             "error": "Échec", "inconclusive": "Non concluante", "queued": "En attente", "running": "En cours"}
    reasons = {"entry_failed": "La page de départ n’a pas pu être chargée.",
               "entry_restricted": "L’accès à la page de départ était restreint.",
               "scenario_budget": "La limite de scénarios a été atteinte.",
               "request_budget": "La limite de requêtes a été atteinte.",
               "approval_revoked": "L’autorisation a changé pendant la mission.",
               "mission_timeout": "Le délai de la mission a expiré.",
               "stopped": "La mission a été interrompue.",
               "incomplete_capabilities": "Certaines capacités n’ont produit aucun verdict concluant.",
               "exploration_exhausted": "La file des scénarios autorisés a été parcourue."}
    reason = finish.get("finish_reason") or summary.get("finish_reason")
    source = "Démonstration Northstar isolée" if config.get("fixture") or config.get("benchmark") else config.get("url")
    parts = ['<div class="tp-report"><header><small>TESTPILOT AI &nbsp; / &nbsp; RAPPORT DE MISSION</small>',
             f'<h1>{esc(source)}</h1><p><b>{esc(state.get(status, status))}</b> · {esc(session.get("created"))}</p>',
             f'<small>Mission {esc(session["id"])}</small>']
    add = parts.append
    for field, label in [("mission", "Objectif"), ("requirements", "Exigences fournies")]:
        if config.get(field):
            add(f"<p><b>{label}</b> · {esc(config[field])}</p>")
    add("</header><h2>Bilan des tests</h2>")
    passed = sum(c.get("passed") is True for c in cases)
    failed = sum(c.get("passed") is False for c in cases)
    metrics = [(len(cases), "Scénarios"), (passed, "Réussis"), (failed, "Échoués"),
               (len(cases)-passed-failed, "Sans verdict"), (confirmed, "Bugs confirmés"),
               (len(bugs)-confirmed, "À vérifier")]
    add('<div class="gridstats">' + "".join(f"<div><b>{n}</b>{label}</div>" for n, label in metrics) + "</div>")
    if cases:
        add("<h3>Déroulement de la mission</h3><ol>" + describe_cases(cases) + "</ol>")
    coverage = document_coverage(groups.get("result", []))
    if coverage:
        add("<h3>Document checks · Contrôles en lecture seule</h3>"
            "<p>Éléments examinés dans les scénarios, hors rejeux. Un élément peut apparaître dans plusieurs états.</p>")
        add(report_table(["Contrôle", "Observations"], list(coverage.items())))
    if reason:
        add(f"<p>{esc(reasons.get(reason, reason))}</p>")
    if status in {"running", "queued"}:
        add("<p>Rapport provisoire. Les résultats et les reproductions peuvent encore évoluer.</p>")
    if not cases or status == "error":
        messages = [r.get("text") for r in groups.get("message", []) if r.get("role") in {"Worker", "Explorer"}]
        if messages:
            add(f"<p>{esc(messages[-1])}</p>")
    if summary and not config.get("benchmark"):
        if summary.get("discovered"):
            add(f"<p>Le navigateur a visité <b>{esc(summary.get('visited'))} URL sur {esc(summary['discovered'])}</b> "
                "découvertes. Les pages inconnues ou inaccessibles restent hors couverture.</p>")
        add(f"<p>Le moteur a effectué {esc(summary.get('requests'))} tentatives de requête en "
            f"{esc(finish.get('seconds', summary.get('seconds')))} s. "
            f"Contrôles concluants hors visites · {esc(summary.get('checks_conclusive'))} sur "
            f"{esc(summary.get('checks_attempted'))} tentés.</p>")
        ai = summary.get("ai")
        if ai:
            label = "assistée par IA" if ai["accepted"] else "déterministe"
            add(f"<p>Planification {label} · {esc(ai['accepted'])} plans acceptés, "
                f"{esc(ai['selected'])} choix concordants et {esc(ai['fallbacks'])} replis.</p>")
        else:
            add(f"<p>Planification · {esc(planning_summary(summary))}</p>")
    if summary.get("testing_mode") in {"interactive", "functional"} and summary.get("checks_conclusive") == 0:
        skipped_count = summary.get("state_coverage", {}).get("interactions", {}).get("skipped", 0)
        add(f"<p><b>Couverture fonctionnelle insuffisante.</b> Aucun contrôle fonctionnel concluant. "
            f"Le moteur a écarté {esc(skipped_count)} commandes. Préparez les accès nécessaires "
            "sur un environnement de test autorisé avant de relancer la mission.</p>")
    if not bugs:
        add("<p>Aucun défaut enregistré sur les contrôles réalisés. Les fonctions non testées restent à vérifier.</p>")
    else:
        add("<p>Un défaut confirmé a été observé une seconde fois dans une session indépendante. "
            "Plusieurs défauts peuvent concerner le même scénario.</p>")
    if groups.get("benchmark"):
        add("<p>Les totaux incluent les scénarios de comparaison. Les essais de référence et les essais avec défauts injectés sont détaillés séparément. "
            "Leurs détections sont exclues du compteur de bugs.</p>")
    if document.get("capabilities"):
        add("<h2>Travail réalisé par capacité</h2><p>Une même visite peut servir à plusieurs capacités.</p>")
        add(report_table(["Capacité", "État", "Progression", "Résultats"],
                         [(r["name"], state.get(r["status"], r["status"]), r["progress"], r["outcome"])
                          for r in document["capabilities"]]))
    for r in groups.get("result", []):
        surface = r.get("state") or {}
        if (surface.get("dialogs") or surface.get("modal")) and not summary.get("checks_conclusive"):
            add(f"<p>Une boîte de dialogue était visible sur {esc(surface.get('url'))}. "
                "Elle peut limiter les interactions. Vérifiez les conditions d’accès avant un nouvel essai.</p>")
            break

    files = set()
    prefix = f"/evidence/{esc(session['id'])}/" if inline else ""
    if bugs:
        add("<h2>Défauts et preuves de reproduction</h2>")
    recommendations = {
        "constraints": "Corriger les bornes du champ puis vérifier les deux valeurs limites.",
        "label": "Faire correspondre l’attribut for du libellé à l’identifiant du champ prévu.",
        "interaction": "Vérifier le gestionnaire d’événement et synchroniser l’état annoncé avec l’affichage.",
        "layout": "Vérifier les largeurs fixes et tester à nouveau sur un écran étroit.",
        "link": "Vérifier la destination et corriger le lien ou la route.",
        "image": "Vérifier la source, la réponse du serveur et le décodage de l’image.",
    }
    for number, bug in enumerate(bugs, 1):
        verdict = "Confirmé par rejeu" if bug.get("confirmed") else "Suspect · à vérifier"
        add(f'<article><small>#{number} · {verdict} · {esc(bug.get("severity"))} · {esc(bug.get("category"))}</small>')
        add(f'<h3>{esc(bug.get("title"))}</h3><p>{esc(bug.get("url"))} · {esc(bug.get("target") or bug.get("phase", ""))}</p>')
        for label, field in [("Attendu", "expected"), ("Observé", "actual"), ("Correction proposée", "suggested_fix")]:
            value = comparison(bug)[0] if field == "expected" else bug.get(field)
            if field == "suggested_fix" and value == bug.get("expected"):
                value = recommendations.get(bug.get("category"))
            if value is not None:
                add(f"<p><b>{label}</b> · {esc(value)}</p>")
        steps = bug.get("reduced") or bug.get("steps") or []
        if steps:
            add("<b>Étapes pour reproduire</b><ol>" + "".join(f"<li>{esc(step)}</li>" for step in steps) + "</ol>")
        videos, images = [], []
        for caption, shot, video in bug_files(bug, groups.get("evidence", []), directory):
            if shot and not printing:
                files.add(shot)
                images.append(f'<a href="{prefix}{shot}" download>Capture · {caption}</a>')
            if video:
                if not printing:
                    files.add(video)
                videos.append((caption, video))
        if printing or standalone:
            images.clear()
            if videos:
                caption, clip = videos[-1] if bug.get("confirmed") else videos[0]
                files.add(clip)
                add(f"<p><b>Vidéo du scénario · {caption}</b> · Ouvrir {esc(clip)} dans le ZIP extrait.</p>")
            else:
                add("<p>Aucune vidéo associée avec certitude à ce défaut.</p>")
        elif videos:
            caption, clip = videos[-1] if bug.get("confirmed") else videos[0]
            add(f'<p><b>Vidéo du scénario · {caption}</b></p>'
                f'<video controls preload="none" src="{prefix}{clip}"></video>')
            for label, video in videos:
                add(f'<a href="{prefix}{video}" download>Vidéo · {label}</a>')
        else:
            add("<p>Aucune vidéo associée avec certitude à ce défaut.</p>")
        add("".join(images))
        logs = (bug.get("logs") or []) + (bug.get("replay_logs") or [])
        if logs:
            add("<details><summary>Journal du navigateur</summary>" + "".join(f"<p>{esc(v)}</p>" for v in logs) + "</details>")
        add("</article>")

    if cases:
        for row in groups.get("result", []):
            case = row["scenario"]
            if case["kind"] not in {"multi", "chaos"}:
                continue
            detail = describe(row)
            add(f"<h3>{esc(case['title'])}</h3><p>{esc(detail['purpose'])}</p>")
            if detail["explanation"]:
                add(f"<p>{esc(detail['explanation'])}</p>")
            if detail["actions"]:
                add("<ol>" + "".join(f"<li>{esc(action)}</li>" for action in detail["actions"]) + "</ol>")
            if detail["users"]:
                add(f"<p>Sessions: {esc(detail['users'])}</p>")
            if detail["timeline"]:
                add(report_table(["UTC", "User", "Action"], detail["timeline"]))
            add(f"<p>{esc(detail['impact'])}</p>")
        add("<h2>Scénarios exécutés</h2>")
        rows = []
        for i, row in enumerate(cases, 1):
            scenario = row.get("scenario", {})
            verdict = "Ignoré" if row.get("interaction_status") == "skipped" else {
                True: "Réussi", False: "Échec", None: "Non concluant"}[row.get("passed")]
            rows.append((i, row.get("trial") or row.get("phase") or scenario.get("kind"), scenario.get("title"),
                         scenario.get("url"), verdict, *comparison(row), row.get("duration")))
        if printing:
            for i, phase, title, url, verdict, expected, actual, duration in rows:
                add(f'<section><b>{i}. {esc(title)} · {verdict}</b><br>{esc(url)} · {esc(phase)} · {esc(duration)} s'
                    f'<br><b>Attendu</b> · {esc(expected)}<br><b>Observé</b> · {esc(actual)}</section>')
        else:
            add(report_table(["N°", "Étape", "Scénario", "URL", "Verdict", "Attendu", "Observé", "Durée (s)"], rows))
    nodes = primary_graph(groups).get("nodes", [])
    if nodes:
        add("<h2>Pages et fonctionnalités découvertes</h2>")
        add(report_table(["Page", "HTTP", "État", "Contrôles concluants", "Ignorés"],
                         [(n["url"], n.get("status"), n["stage"], n["checks"], n["skipped"])
                          for n in page_results(nodes, groups.get("result", []), bugs)]))
    skipped = [(n.get("url"), c.get("name"), c.get("status"), c.get("outcome"))
               for n in groups.get("state_graph", [{}])[-1].get("nodes", [])
               for c in n.get("checks", {}).values() if c.get("status") != "tested"]
    if skipped:
        add("<h2>Limites et contrôles non réalisés</h2>")
        add(report_table(["Page", "Élément", "État", "Motif"], skipped))
    if groups.get("benchmark"):
        add(f"<p>{esc(benchmark_summary(groups['benchmark']))}</p>")
        add("<h2>Comparaison des stratégies</h2>")
        add(report_table(["Stratégie", "Variante", "Graine", "Tests", "Requêtes", "Détections", "Secondes"],
                         [[r.get(k) for k in ("strategy", "variant", "seed", "tests", "requests", "true_positives", "seconds")]
                          for r in groups["benchmark"]]))
    for key, title, fields in [("participant", "Sessions simultanées", ("user", "status")),
                               ("fault", "Pannes simulées", ("name", "stage", "actual")),
                               ("hypothesis", "Hypothèses non vérifiées", ("key", "text")),
                               ("action", "Journal des actions et des rejeux", ("phase", "name")),
                               ("message", "Journal de mission", ("role", "text"))]:
        if groups.get(key):
            add(f"<details><summary>{title} ({len(groups[key])})</summary>")
            add(report_table(fields, [[r.get(k) for k in fields] for r in groups[key]]) + "</details>")
    add("</div>")
    body = "".join(parts)
    if inline:
        return body, files
    return (f'<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>TestPilot AI · Rapport</title>'
            f'<style>body{{background:#101926;margin:auto;max-width:1150px;padding:22px}}{REPORT_STYLE}</style>'
            f'<body>{body}</body></html>'), files


def write_reports(store, run, directory):
    document = result_document(store, run)
    report, _ = render_report(document, directory)
    for name, content in (("report.json", json.dumps(document, indent=2, ensure_ascii=False)), ("report.html", report)):
        path = directory / name
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_text(content, encoding="utf-8")
        temp.replace(path)

def report_pdf(document, directory):
    import os
    from playwright.sync_api import sync_playwright

    browsers = Path(__file__).resolve().parents[1] / ".browsers"
    if browsers.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(browsers))
    source, _ = render_report(document, directory, printing=True)
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv("TESTPILOT_CHROMIUM"))
        try:
            page = browser.new_page(offline=True, java_script_enabled=False, service_workers="block")
            print_style = """
                body{padding:0;background:white}
                .tp-report{font:10pt/1.45 Arial,sans-serif}
                .tp-report table{table-layout:fixed;font-size:9pt}
                .tp-report th,.tp-report td{min-width:0;padding:5px}
                .tp-report .gridstats{grid-template-columns:repeat(3,1fr)}
                .tp-report h2,.tp-report summary{break-after:avoid;color:#175784!important}
                .tp-report section{padding:9px 0;border-bottom:1px solid #bbcbd9}
                .tp-report section,.tp-report tr{break-inside:avoid}
            """
            source = source.replace("</style>", print_style + "</style>", 1)
            page.set_content(source.replace("<details>", "<details open>"))
            return page.pdf(format="A4", display_header_footer=True, header_template="<span></span>",
                            margin=dict(top="14mm", bottom="18mm", left="15mm", right="15mm"),
                            footer_template='<div style="width:100%;text-align:center;font:9px Arial">TestPilot AI · '
                                            '<span class="pageNumber"></span> / <span class="totalPages"></span></div>')
        finally:
            browser.close()


def report_bundle(document, directory):
    import tempfile
    import zipfile

    report = report_pdf(document, directory)
    _, files = render_report(document, directory, printing=True)
    target = directory / "report-with-evidence.zip"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
        path = Path(temp.name)
    try:
        with zipfile.ZipFile(path, "w") as output:
            output.writestr("report.pdf", report, compress_type=zipfile.ZIP_DEFLATED)
            for name in sorted(files):
                output.write(directory / name, name)
        path.replace(target)
        return target
    finally:
        path.unlink(missing_ok=True)
