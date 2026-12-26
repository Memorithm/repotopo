"""Message catalogs (English default, French, Japanese, Korean).

Catalogs live in `locales/<lang>.json` as flat `key -> template` maps shared
with the web report (`site/i18n.js` implements the same rules):

- `{name}` is replaced by the parameter `name`;
- `{name|one|other}` picks `one` when the parameter is 1 (English) or at most 1
  (French), `other` otherwise (Japanese and Korean use the same word twice);
- a parameter may itself be a message, `{"k": key, "p": {...}}`, or a list of
  messages joined with `; `.

Generated texts (issues, link reasons, overlay findings) keep their message
form next to the English rendering so that the report can switch language.
"""

import json
import os
import re

LANGS = ("en", "fr", "ja", "ko")
DEFAULT = "en"
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locales")
_CACHE = {}
_TOKEN = re.compile(r"\{(\w+)(?:\|([^|{}]*)\|([^|{}]*))?\}")


def catalog(lang):
    if lang not in _CACHE:
        path = os.path.join(_DIR, f"{lang}.json")
        with open(path, encoding="utf-8") as handle:
            _CACHE[lang] = json.load(handle)
    return _CACHE[lang]


def catalogs():
    return {lang: catalog(lang) for lang in LANGS}


def M(key, **params):
    """A message to render later, in any language."""
    return {"k": key, "p": params} if params else {"k": key}


def _one(lang, n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return False
    return n <= 1 if lang == "fr" else n == 1


def join(parts):
    """Sentences (ending with . 。 ！ ？) are joined by a space, fragments by "; "."""
    out = ""
    for p in parts:
        if out:
            out += " " if out.rstrip().endswith((".", "。", "!", "?", "！", "？")) else "; "
        out += p
    return out


def render(msg, lang=DEFAULT):
    """Render a message, a list of messages or a plain value."""
    if isinstance(msg, list):
        return join([render(m, lang) for m in msg])
    if not isinstance(msg, dict) or "k" not in msg:
        return "" if msg is None else str(msg)
    cat = catalog(lang)
    template = cat.get(msg["k"])
    if template is None:
        template = catalog(DEFAULT).get(msg["k"], msg["k"])
    params = msg.get("p", {})

    def sub(match):
        name, one, other = match.group(1), match.group(2), match.group(3)
        value = params.get(name)
        if one is not None:
            return one if _one(lang, value) else other
        return render(value, lang)

    return _TOKEN.sub(sub, template)


def t(key, lang=DEFAULT, **params):
    return render(M(key, **params), lang)


def localize_issue(issue, lang):
    """Copy of an issue with its texts in `lang` (when it carries messages)."""
    msg = issue.get("msg")
    if not msg or lang == DEFAULT:
        return issue
    out = dict(issue)
    for field, value in msg.items():
        out[field] = render(value, lang)
    out["links"] = [dict(link, label=render(link.get("label_msg", link["label"]), lang),
                         reasons=[render(r, lang) for r in link.get("reasons_msg", link["reasons"])])
                    for link in issue.get("links", [])]
    return out
