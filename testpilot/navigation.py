"""Read-only navigation discovery for rendered documents and SPA routes."""

import re
from urllib.parse import urlsplit, urlunsplit

ROUTED_CONTROLS = (
    "button[data-route],button[data-href],button[data-to],"
    "[role=link][data-route],[role=link][data-href],[role=link][href],"
    "[role=menuitem][data-route],[role=tab][data-route]"
)


MUTATION = r"\b(delete|remove|reset|checkout|order|pay|purchase|submit|send|publish|save|sign|log|register|subscribe|confirm|archive|export|download|upload|uninstall|purge|erase|cancel order|supprimer|payer|acheter|envoyer|enregistrer|confirmer|connexion|déconnecter)\b"


def mutation_label(name):
    return bool(re.search(MUTATION, name, re.I))


def route_fragment(fragment):
    return fragment if fragment.startswith(("/", "!/")) and not fragment.startswith(("//", "!//")) else ""


def page_url(url):
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=parts.path or "/", fragment=route_fragment(parts.fragment)))


def route_key(url):
    parts = urlsplit(url)
    fragment = route_fragment(parts.fragment)
    return (parts.path or "/") + ("#" + fragment if fragment else "")


# Bounded inspection of open component trees. Closed roots remain private.
ROOTS = """() => {
    const roots = [document];
    let remaining = 3000;
    for (const root of roots) {
        const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT);
        while (remaining > 0 && roots.length < 32 && walker.nextNode()) {
            remaining--;
            if (walker.currentNode.shadowRoot) roots.push(walker.currentNode.shadowRoot);
        }
    }
    return roots;
}"""


# Look for rendered content, not framework mount IDs. Re-sample the live DOM
# even when hydration replaces the original root or changes only CSS visibility.
WAIT_FOR_RENDER = r"""({limit, grace}) => new Promise(resolve => {
    const start = performance.now();
    let changed = start, previous = "";
    const visible = el => el.getClientRects().length && getComputedStyle(el).visibility === "visible";
    const sample = () => {
        const now = performance.now(), elapsed = now - start;
        const text = document.body?.innerText?.trim() || "";
        const count = (__ROOTS__)().flatMap(root => [...root.querySelectorAll(
            'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=tab],[role=link],[role=menuitem]'
        )].slice(0,160)).slice(0,160).filter(visible).length;
        const busy = [...document.querySelectorAll('[aria-busy=true],progress:not([value]),[role=progressbar]')]
            .slice(0,20).some(visible);
        const media = [...document.querySelectorAll("img,video,canvas,svg,iframe")].slice(0,40).some(visible);
        const content = Boolean(text || count || media);
        const main = document.querySelector("main,[role=main]");
        const pending = Boolean(main && (main.getAttribute("aria-busy") === "true" ||
            (!main.innerText.trim() && !main.querySelector("button,input,select,textarea,a[href],img,video,canvas"))));
        const state = [text.slice(0,300), count, busy, media, pending].join("|");
        if (state !== previous) { previous = state; changed = now; }
        const scripted = document.scripts.length > 0;
        const ready = content && !busy && (!scripted || (now - changed >= 160 &&
            ((count > 0 && !pending) || elapsed >= grace)));
        if (ready || elapsed >= limit) {
            resolve({content, busy, mainBusy:main?.getAttribute("aria-busy") === "true",
                     controls:count, waited_ms:Math.round(elapsed)});
        } else setTimeout(sample, 80);
    };
    sample();
})""".replace("__ROOTS__", ROOTS)


INVENTORY = """routes => {
    const roots = (__ROOTS__)();
    const collect = (selector, limit) => roots.flatMap(root =>
        [...root.querySelectorAll(selector)].slice(0,limit)).slice(0,limit);
    const safeHost = node => {
        for (let host = node.getRootNode().host; host; host = host.getRootNode().host) {
            if (host.closest('form,[hidden],[inert],[aria-hidden=true]') || host.isContentEditable) return false;
        }
        return true;
    };
    const label = node => ((node.getAttribute('aria-labelledby') || '').split(/\\s+/)
        .map(id => node.getRootNode().getElementById(id)?.textContent).filter(Boolean).join(' ') ||
        node.getAttribute('aria-label') || node.labels?.[0]?.innerText ||
        node.getAttribute('name') || (node.tagName === 'FORM' ? '' : node.innerText) || '').trim().slice(0, 90);
    // Leave the final quota to Python after origin, safety and duplicate checks.
    const links = collect(routes, 600).flatMap(node => {
        const anchor = node.matches('a[href]');
        if (node.getRootNode() !== document && (!anchor || !safeHost(node) ||
            !node.getClientRects().length || node.closest('form,[inert],[aria-hidden=true]'))) return [];
        if (!anchor && (node.matches(':disabled,[aria-disabled="true"],[type=submit]') ||
                        (node.tagName === 'BUTTON' && node.form && node.type === 'submit'))) return [];
        const declared = anchor ? node.href : (node.dataset.route || node.dataset.href ||
            node.dataset.to || node.getAttribute('href'));
        if (!declared) return [];
        try {
            return [{url: new URL(declared, document.baseURI).href, label: label(node),
                workflow: node.dataset.workflow || '', source_kind: anchor ? 'link' : 'declared route',
                interactive_candidate: !node.form && !node.isContentEditable && !node.matches(':disabled,[aria-disabled=true]') &&
                    !node.closest('form,[inert],[aria-hidden=true]') && !!node.getClientRects().length &&
                    getComputedStyle(node).visibility === 'visible'}];
        } catch { return []; }
    });
    const controls = collect(
        'form,button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],[role=tab],' +
        '[role=menuitem],[role=search]'
    , 300).filter(node => node.getClientRects().length && getComputedStyle(node).visibility === 'visible')
        .slice(0,60).map(node => ({
        tag: node.tagName.toLowerCase(), label: label(node), role: node.getAttribute('role') || '',
        method: node.tagName === 'FORM' ? node.method.toUpperCase() : ''
    }));
    return {links, controls};
}""".replace("__ROOTS__", ROOTS)
