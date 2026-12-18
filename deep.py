# SPDX-License-Identifier: GPL-3.0-or-later
"""wordbird translate-deep: machine translation with Google's TranslateGemma,
run locally by Ollama, for text and for whole documents (.tex, .docx, .pdf,
.txt, .md), which come back as translated files of the same kind.

The model isn't part of the package: on first use wordbird asks whether to
download it into Ollama ([J/N]). Ollama is reached at $OLLAMA_HOST (default
127.0.0.1:11434); WORDBIRD_TRANSLATE_MODEL picks another size
(translategemma:4b, :12b, :27b).
"""

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

DEFAULT_MODEL = "translategemma:12b"
MODEL_SIZES = {"translategemma:4b": "3.3 GB", "translategemma:12b": "8.1 GB", "translategemma:27b": "17 GB",
               "translategemma:latest": "3.3 GB", "translategemma": "3.3 GB"}

PROMPT = (
    "You are a professional {sl} ({sc}) to {tl} ({tc}) translator. Your goal is to accurately convey the "
    "meaning and nuances of the original {sl} text while adhering to {tl} grammar, vocabulary, and cultural "
    "sensitivities. Produce only the {tl} translation, without any additional explanations or commentary. "
    "Please translate the following {sl} text into {tl}:\n\n\n{text}"
)


class DeepError(Exception):
    pass


# --- Ollama -----------------------------------------------------------------

def host():
    h = os.environ.get("OLLAMA_HOST") or "127.0.0.1:11434"
    if not h.startswith("http"):
        h = "http://" + h
    return h.replace("://0.0.0.0", "://127.0.0.1").rstrip("/")


def _request(path, payload=None, stream=False, timeout=600):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(host() + path, data=data,
                                 headers={"Content-Type": "application/json"} if data else {})
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        raise DeepError(f"Ollama doesn't answer at {host()} ({getattr(e, 'reason', e)}). "
                        "Is it running? (computah: systemctl status ollama)")
    if stream:
        return resp
    with resp:
        return json.loads(resp.read() or b"{}")


def installed_models():
    return {m.get("name") for m in _request("/api/tags").get("models", [])}


def has_model(model):
    names = installed_models()
    return model in names or (":" not in model and model + ":latest" in names)


def pull(model, out=sys.stderr):
    """Download the model into Ollama, showing progress."""
    resp = _request("/api/pull", {"model": model, "stream": True}, stream=True, timeout=None)
    last = ""
    with resp:
        for line in resp:
            if not line.strip():
                continue
            msg = json.loads(line)
            if msg.get("error"):
                raise DeepError("Ollama: " + msg["error"])
            status = msg.get("status", "")
            if msg.get("total") and msg.get("completed") is not None:
                pct = 100 * msg["completed"] / msg["total"]
                text = f"\r{status[:40]:<40} {pct:5.1f}% of {msg['total'] / 1e9:.1f} GB"
            else:
                text = f"\r{status[:60]:<60}"
            if text != last:
                out.write(text)
                out.flush()
                last = text
    out.write("\n")


def ensure_model(model, ask=input, interactive=None):
    """True when the model is there, after asking to install it if it isn't."""
    if has_model(model):
        return True
    interactive = sys.stdin.isatty() if interactive is None else interactive
    size = MODEL_SIZES.get(model, "several GB")
    if not interactive:
        raise DeepError(f"the translation model {model} ({size}) isn't installed; run wordbird translate-deep "
                        f"in a terminal to install it, or: ollama pull {model}")
    print(f"translate-deep needs the translation model {model} ({size} download, kept by Ollama).")
    while True:
        try:
            ans = ask("Install it now? [J/N] ").strip().lower()
        except EOFError:
            ans = "n"
        if ans in ("j", "ja", "y", "yes"):
            pull(model)
            return True
        if ans in ("n", "nein", "no", ""):
            return False


def chat(model, prompt):
    r = _request("/api/chat", {"model": model, "stream": False, "options": {"temperature": 0},
                               "messages": [{"role": "user", "content": prompt}]})
    if r.get("error"):
        raise DeepError("Ollama: " + r["error"])
    return (r.get("message") or {}).get("content", "").strip()


# --- Text ----------------------------------------------------------------------

class Translator:
    def __init__(self, model, src, tgt, names, backend=None):
        self.model = model
        self.src, self.tgt = src, tgt
        self.sl, self.tl = names(src), names(tgt)
        self.backend = backend or chat  # tests pass a stand-in
        self.cache = {}
        self.done = 0

    def one(self, text):
        """Translate one unit (a paragraph at most), keeping its outer spaces."""
        if not re.search(r"[^\W\d_]", text):
            return text
        lead = text[:len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        core = text.strip()
        if core not in self.cache:
            prompt = PROMPT.format(sl=self.sl, sc=self.src, tl=self.tl, tc=self.tgt, text=core)
            self.cache[core] = self.backend(self.model, prompt)
            self.done += 1
            if sys.stderr.isatty():
                sys.stderr.write(f"\rtranslated {self.done} passages")
                sys.stderr.flush()
        return lead + self.cache[core] + trail

    def text(self, text, limit=1500):
        """Paragraph by paragraph (blank lines kept); long ones by sentences."""
        parts = re.split(r"(\n\s*\n)", text)
        out = []
        for p in parts:
            if re.fullmatch(r"\n\s*\n", p) or not p.strip():
                out.append(p)
            elif len(p) <= limit:
                out.append(self.one(p))
            else:
                chunk, chunks = "", []
                for s in re.split(r"(?<=[.!?…])\s+", p):
                    if chunk and len(chunk) + len(s) > limit:
                        chunks.append(chunk)
                        chunk = ""
                    chunk += (" " if chunk else "") + s
                chunks.append(chunk)
                out.append(" ".join(self.one(c) for c in chunks))
        return "".join(out)


# --- LaTeX ---------------------------------------------------------------------
# The source is cut into what is translated (prose) and what is kept as it is
# (commands, their arguments, math, comments, verbatim, environment names).
# Commands whose argument is prose (\section, \emph, \caption, \footnote …)
# keep the command and translate the argument. Unknown commands, including
# the document's own macros, are kept whole: better untranslated than broken.

TEX_PROSE_ARG = {
    "part", "chapter", "section", "subsection", "subsubsection", "paragraph", "subparagraph",
    "caption", "title", "subtitle", "emph", "textbf", "textit", "textsc", "textsl", "textup", "textrm",
    "textsf", "textmd", "textnormal", "underline", "uline", "footnote", "footnotetext", "marginpar",
    "thanks", "mbox", "text", "frametitle", "framesubtitle", "intertext", "shortintertext", "enquote",
    "textquote", "item", "dedication", "epigraph",
}
TEX_SECOND_ARG = {"href": 1, "hyperref": 0}   # \href{url}{prose}: only that argument
TEX_KEEP_ENVS = {
    "verbatim", "verbatim*", "Verbatim", "lstlisting", "minted", "comment", "equation", "equation*",
    "align", "align*", "alignat", "alignat*", "gather", "gather*", "multline", "multline*", "eqnarray",
    "eqnarray*", "displaymath", "math", "flalign", "flalign*", "tikzpicture", "forest", "filecontents",
    "filecontents*", "luacode", "pycode", "Code", "algorithmic", "algorithm2e", "IEEEeqnarray",
}


def _match_brace(s, i, open_="{", close="}"):
    """Index after the group that starts at s[i] (== open_)."""
    depth = 0
    j = i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == open_:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return len(s)


def tex_segments(s):
    """[(kind, text)] with kind "t" (prose) or "k" (keep)."""
    out = []

    def keep(x):
        if out and out[-1][0] == "k":
            out[-1] = ("k", out[-1][1] + x)
        else:
            out.append(("k", x))

    def prose(x):
        if out and out[-1][0] == "t":
            out[-1] = ("t", out[-1][1] + x)
        else:
            out.append(("t", x))

    def args_end(i):
        """Skip a command's star, optional and mandatory arguments."""
        if i < len(s) and s[i] == "*":
            i += 1
        while True:
            k = i
            while k < len(s) and s[k] in " \t" and k - i < 2:
                k += 1
            if k < len(s) and s[k] == "[":
                i = _match_brace(s, k, "[", "]")
            elif k < len(s) and s[k] == "{":
                i = _match_brace(s, k)
            else:
                return i

    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "%":
            j = s.find("\n", i)
            j = n if j < 0 else j + 1
            keep(s[i:j])
            i = j
        elif c == "$":
            if s.startswith("$$", i):
                j = s.find("$$", i + 2)
                j = n if j < 0 else j + 2
            else:
                j = i + 1
                while j < n and s[j] != "$":
                    j += 2 if s[j] == "\\" else 1
                j = min(j + 1, n)
            keep(s[i:j])
            i = j
        elif c == "\\":
            m = re.match(r"\\([A-Za-z@]+|.)", s[i:])
            name = m.group(1)
            j = i + len(m.group(0))
            if name in ("(", "["):
                end = s.find("\\)" if name == "(" else "\\]", j)
                end = n if end < 0 else end + 2
                keep(s[i:end])
                i = end
            elif name == "begin":
                m2 = re.match(r"\s*\{([^}]*)\}", s[j:])
                env = m2.group(1) if m2 else ""
                if env in TEX_KEEP_ENVS:
                    end = s.find("\\end{" + env + "}", j)
                    end = n if end < 0 else end + len("\\end{" + env + "}")
                    keep(s[i:end])
                    i = end
                else:
                    e = args_end(j)
                    keep(s[i:e])
                    i = e
            elif name in TEX_PROSE_ARG or name in TEX_SECOND_ARG:
                # The command, then its optional arguments, kept; its {prose}
                # argument(s) translated (for \href only the second).
                k = j + (1 if j < n and s[j] == "*" else 0)
                keep(s[i:k])
                skip = TEX_SECOND_ARG.get(name, 0)
                argno = 0
                while True:
                    before = k
                    while k < n and s[k] in " \t":
                        k += 1
                    if k < n and s[k] in "[{" and k > before and not (s[k] == "{" and name == "item"):
                        keep(s[before:k])
                    if k < n and s[k] == "[":
                        e = _match_brace(s, k, "[", "]")
                        if name == "item":
                            keep("[")
                            for kind, x in tex_segments(s[k + 1:e - 1]):
                                (prose if kind == "t" else keep)(x)
                            keep("]")
                        else:
                            keep(s[k:e])
                        k = e
                    elif k < n and s[k] == "{" and name != "item":
                        e = _match_brace(s, k)
                        if argno < skip:
                            keep(s[k:e])
                        else:
                            keep("{")
                            for kind, x in tex_segments(s[k + 1:e - 1]):
                                (prose if kind == "t" else keep)(x)
                            keep("}")
                        argno += 1
                        k = e
                    else:
                        k = before  # spaces after the last argument are the text's
                        break
                i = k
            elif len(name) == 1 and not name.isalpha():
                keep(s[i:j])   # \%, \&, \\, \, …
                i = j
            else:
                e = args_end(j)
                keep(s[i:e])
                i = e
        elif c == "{":
            e = _match_brace(s, i)
            keep("{")
            for kind, x in tex_segments(s[i + 1:e - 1]):
                (prose if kind == "t" else keep)(x)
            keep("}")
            i = e
        elif c in "&~":
            keep(c)
            i += 1
        else:
            j = i
            while j < n and s[j] not in "%$\\{&~":
                j += 1
            prose(s[i:j])
            i = j
    return out


def tex_units(segs):
    """Group segments into passages: split at blank lines and at kept parts
    that contain a line break (environments, \\section …); inline kept parts
    stay inside the passage."""
    units, cur = [], []
    for kind, x in segs:
        if kind == "t" and re.search(r"\n\s*\n", x):
            pieces = re.split(r"(\n\s*\n)", x)
            for p in pieces:
                if re.fullmatch(r"\n\s*\n", p):
                    units.append(cur)
                    units.append([("k", p)])
                    cur = []
                elif p:
                    cur.append(("t", p))
        elif kind == "k" and "\n" in x:
            units.append(cur)
            units.append([("k", x)])
            cur = []
        else:
            cur.append((kind, x))
    units.append(cur)
    return [u for u in units if u]


def translate_tex(src, tr):
    out = []
    for unit in tex_units(tex_segments(src)):
        if not any(k == "t" and re.search(r"[^\W\d_]", x) for k, x in unit):
            out.append("".join(x for _, x in unit))
            continue
        # Kept parts inside the passage become numbered tags the model leaves
        # alone; if any is lost or doubled, translate the prose pieces alone.
        tagged, keeps = [], []
        for kind, x in unit:
            if kind == "k":
                tagged.append(f"<x{len(keeps)}/>")
                keeps.append(x)
            else:
                tagged.append(x)
        text = "".join(tagged)
        result = tr.one(text) if keeps else tr.one(text)
        found = re.findall(r"<x(\d+)/>", result)
        if keeps and sorted(map(int, found)) != list(range(len(keeps))):
            result = "".join(x if k == "k" else tr.one(x) for k, x in unit)
        else:
            result = re.sub(r"<x(\d+)/>", lambda m: keeps[int(m.group(1))], result)
        out.append(result)
    return "".join(out)


# --- Word (.docx) ----------------------------------------------------------------
# Each paragraph (w:p) is translated as a whole: its text goes into its first
# text run, the other runs are emptied. Paragraph and first-run formatting
# stay; formatting of single words inside a paragraph (one bold word) is lost.

DOCX_PARTS = re.compile(r"word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")
W_P = re.compile(r"<w:p[ >].*?</w:p>", re.S)
W_T = re.compile(r"(<w:t(?: [^>]*)?>)(.*?)(</w:t>)|<w:t(?: [^>]*)?/>", re.S)


def _docx_paragraph(p, tr):
    texts = [html.unescape(m.group(2) or "") for m in W_T.finditer(p)]
    whole = "".join(texts)
    if not re.search(r"[^\W\d_]", whole):
        return p
    new = tr.one(whole)
    first = [True]

    def repl(m):
        if m.group(1) is None:
            return m.group(0)
        if first[0]:
            first[0] = False
            return '<w:t xml:space="preserve">' + html.escape(new, quote=False) + "</w:t>"
        return '<w:t xml:space="preserve"></w:t>'

    return W_T.sub(repl, p)


def translate_docx(path, out, tr):
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if DOCX_PARTS.match(item.filename):
                xml = data.decode("utf-8")
                xml = W_P.sub(lambda m: _docx_paragraph(m.group(0), tr), xml)
                data = xml.encode("utf-8")
            zout.writestr(item, data)


# --- PDF -----------------------------------------------------------------------------
# A PDF holds placed glyphs, not paragraphs, so it can't be edited in place.
# Its text is read page by page (pdftotext), translated paragraph by
# paragraph, and set as a new PDF with the same pages (typst). Layout,
# images and fonts of the original are not kept.

def pdf_pages(path):
    exe = shutil.which("pdftotext")
    if not exe:
        raise DeepError("pdftotext (poppler) is not installed")
    r = subprocess.run([exe, "-enc", "UTF-8", path, "-"], capture_output=True, text=True)
    if r.returncode != 0:
        raise DeepError("pdftotext: " + r.stderr.strip())
    return r.stdout.split("\f")


def pdf_paragraphs(page):
    paras = []
    for block in re.split(r"\n\s*\n", page):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        text = ""
        for l in lines:
            if text.endswith("-") and l[:1].islower():
                text = text[:-1] + l      # hyphenated at the line end
            else:
                text += (" " if text else "") + l
        paras.append(text)
    return paras


def typst_string(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def translate_pdf(path, out, tr, lang):
    pages = pdf_pages(path)
    while pages and not pages[-1].strip():
        pages.pop()
    doc = [f'#set text(lang: "{lang}")', '#set par(justify: true)', ""]
    for n, page in enumerate(pages):
        if n:
            doc.append("#pagebreak()")
        for p in pdf_paragraphs(page):
            doc.append("#" + typst_string(tr.one(p)))
            doc.append("")
    exe = shutil.which("typst")
    if not exe:
        raise DeepError("typst is not installed, so the translated PDF can't be set")
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "translated.typ")
        with open(src, "w", encoding="utf-8") as f:
            f.write("\n".join(doc))
        r = subprocess.run([exe, "compile", src, out], capture_output=True, text=True)
        if r.returncode != 0:
            raise DeepError("typst: " + r.stderr.strip())


# --- Files ---------------------------------------------------------------------------

KINDS = {".tex": "tex", ".ltx": "tex", ".docx": "docx", ".pdf": "pdf", ".txt": "txt", ".md": "txt"}


def output_path(path, tgt, given=None):
    if given:
        return given
    stem, ext = os.path.splitext(path)
    return f"{stem}.{tgt}{ext}"


def translate_file(path, tr, tgt, out=None):
    ext = os.path.splitext(path)[1].lower()
    kind = KINDS.get(ext)
    if not kind:
        raise DeepError(f"can't translate {ext or 'that'} files: .tex, .docx, .pdf, .txt and .md")
    dest = output_path(path, tgt, out)
    if kind == "docx":
        translate_docx(path, dest, tr)
    elif kind == "pdf":
        translate_pdf(path, dest, tr, tgt)
    else:
        with open(path, encoding="utf-8") as f:
            src = f.read()
        result = translate_tex(src, tr) if kind == "tex" else tr.text(src)
        with open(dest, "w", encoding="utf-8") as f:
            f.write(result)
    return dest
