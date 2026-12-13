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


WAIT_FOR_RENDER = """({limit, routes}) => {
    const root = document.querySelector('#root,#app,#__next,#__nuxt,[data-reactroot],[data-v-app]');
    if (!root || document.querySelector(routes) ||
        (root.textContent.trim() && root.getAttribute('aria-busy') !== 'true')) return;
    return new Promise(resolve => {
        const finish = () => { clearTimeout(timer); observer.disconnect(); resolve(); };
        const observer = new MutationObserver(() => {
            if (document.querySelector(routes) ||
                (root.textContent.trim() && root.getAttribute('aria-busy') !== 'true')) finish();
        });
        const timer = setTimeout(finish, limit);
        observer.observe(document.documentElement, {subtree: true, childList: true, attributes: true, characterData: true});
    });
}"""


INVENTORY = """routes => {
    const label = node => ((node.getAttribute('aria-labelledby') || '').split(/\\s+/)
        .map(id => document.getElementById(id)?.textContent).filter(Boolean).join(' ') ||
        node.getAttribute('aria-label') || node.labels?.[0]?.innerText ||
        node.getAttribute('name') || (node.tagName === 'FORM' ? '' : node.innerText) || '').trim().slice(0, 90);
    const links = [...document.querySelectorAll(routes)].slice(0, 120).flatMap(node => {
        const anchor = node.matches('a[href]');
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
    const controls = [...document.querySelectorAll(
        'form,button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],[role=tab],' +
        '[role=menuitem],[role=search]'
    )].slice(0, 60).map(node => ({
        tag: node.tagName.toLowerCase(), label: label(node), role: node.getAttribute('role') || '',
        method: node.tagName === 'FORM' ? node.method.toUpperCase() : ''
    }));
    return {links, controls};
}"""
