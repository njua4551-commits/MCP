"""Project-scoped OpenCode memory and optional Letta/Hermes integrations."""
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from functools import cache
from pathlib import Path

import yaml

HOME = Path.home()
DATA = HOME / ".local/share/agent-bridge"
MODEL = DATA / "model"
HERMES = HOME / ".hermes"
MEMFS = HOME / ".letta/lc-local-backend/memfs"
SECRET = re.compile(
    r"(?i)-----BEGIN .*PRIVATE KEY|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA)[\w-]{12,}"
    r"""|(?:password|contraseña|secret|token|api[_-]?key|authorization)["']?\s*[:=]\s*\S+"""
    r"|bearer\s+\S+|://[^/\s]+:[^/\s]+@|\beyJ[\w-]+\.[\w-]+\.[\w-]+"
)


def check(ok, msg="Datos no válidos"):
    if not ok:
        raise ValueError(msg)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(text.encode())
    os.replace(f.name, path)


def load(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def run(args, cwd, text=None, *, accepted=(0,)):
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "TMPDIR")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               HERMES_HOME=str(HERMES))
    out = subprocess.run(args, cwd=cwd, input=text or "", capture_output=True, text=True,
                         env=env, timeout=25, check=False)
    if args[:2] == ["hermes", "send"]:
        try:
            reply = json.loads(out.stdout)
        except json.JSONDecodeError:
            raise ValueError("Hermes no confirmó el envío") from None
        check(isinstance(reply, dict), "Respuesta de Hermes no válida")
        check(not reply.get("skipped"), "Hermes omitió el envío")
        check(not out.returncode and reply.get("success") and not reply.get("error"),
              "Envío no confirmado. Revisa el canal y el destino predeterminado en Gateway.")
    check(out.returncode in accepted, f"{args[0]}: operación fallida ({out.returncode})")
    return out.stdout.strip()


def clean(text, limit):
    check(isinstance(text, str) and 0 < len(text.strip()) <= limit
          and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", text))
    check(not SECRET.search(text), "Posible secreto: no se guardó ni se envió")
    return text.strip()


def valid_name(name):
    return isinstance(name, str) and re.fullmatch("[a-z0-9][a-z0-9-]{0,36}", name)


def skill_body(doc):
    return doc.partition("\n---\n")[2].strip() if doc.startswith("---\n") else doc.strip()


def skill_text(value):
    # Manuals contain credential examples. Redact before splitting into pages.
    value = re.sub(r"-----BEGIN [^-\n]*PRIVATE KEY-----.*?(?:-----END [^-\n]*PRIVATE KEY-----|\Z)",
                   "[omitido]", value, flags=re.DOTALL)
    return "\n".join("[omitido]" if SECRET.search(line) else line for line in value.split("\n"))


@cache
def model_ready():
    return all((MODEL / name).is_file() and (MODEL / name).stat().st_size > 0
               for name in ("tokenizer.json", "model_quantized.onnx"))


@cache
def disabled_skills():
    config = HERMES / "config.yaml"
    try:
        data = yaml.safe_load(config.read_text()) if config.exists() else {}
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    if data is not None and not isinstance(data, dict):
        return None
    prefs = (data or {}).get("skills") or {}
    if not isinstance(prefs, dict):
        return None
    platforms = prefs.get("platform_disabled") or {}
    if not isinstance(platforms, dict):
        return None
    disabled = set()
    for group in (prefs.get("disabled"), platforms.get("cli")):
        if isinstance(group, str):
            group = [group]
        if isinstance(group, list):
            disabled.update(str(item).strip() for item in group)
    return disabled


@cache
def encoder():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    tok.enable_truncation(max_length=128)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    session = ort.InferenceSession(str(MODEL / "model_quantized.onnx"), opts)
    return tok, session


def vectores(texts):
    import numpy as np
    tok, session = encoder()
    for text in texts:
        ids = np.array([tok.encode(text).ids], dtype=np.int64)
        vector = session.run(None, {"input_ids": ids, "attention_mask": np.ones_like(ids),
                                    "token_type_ids": np.zeros_like(ids)})[0][0].mean(axis=0)
        yield (vector / max(float(np.linalg.norm(vector)), 1e-9)).tolist()


def words(text):
    plain = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return set(re.findall(r"\b(?:qr|[\w-]{3,})\b", plain)) - set("las los para con una del que como por este".split())


class Bridge:
    def __init__(self, directory):
        project = Path(directory).resolve(strict=True)
        check(project.is_dir())
        self.directory = project
        self.key = digest(str(project))[:16]
        self.state = DATA / "projects" / self.key
        self.state.mkdir(parents=True, exist_ok=True)
        self.lock = (self.state / "lock").open("a")
        # A migration holds the directory exclusively until the store is published.
        gate = os.open(DATA, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(gate, fcntl.LOCK_SH)
            fcntl.flock(self.lock, fcntl.LOCK_EX)
        finally:
            os.close(gate)
        self.settings = self.state / "settings.json"
        self.generation = self.state / "generation"
        self.cfg = {"recall": True, "learning": True, "remember": True, "semantic": True, "hidden": [],
                    **load(self.settings, {})}
        self.agent = self.state / "agent"
        store = DATA / "memory-v1"
        self.local = store.is_dir()
        self.marker = self.state / "local-memory"
        check(not store.is_symlink() and (self.local or not self.marker.exists()),
              "Almacén de recuerdos no disponible")
        self.notes = store / self.key
        if self.local:
            check(self.notes.resolve() == self.notes and not self.notes.is_symlink())
            if self.notes.exists():
                check((self.notes / ".git").is_dir() and not (self.notes / ".git").is_symlink(),
                      "Repositorio de recuerdos no válido")
            else:
                check(not self.marker.exists() and not self.agent.exists(), "Falta migrar o recuperar recuerdos")
        self._root = None

    @property
    def root(self):
        if self._root is None and self.agent.exists():
            try:
                self._root = self.memory(self.agent.read_text())
            except (OSError, ValueError):
                if not self.local:
                    raise
        return self._root

    def repository(self, kind):
        if self.local and kind == "memory":
            return self.notes if self.notes.is_dir() else None
        return self.root

    def memory(self, agent):
        check(re.fullmatch(r"agent-local-[0-9a-f-]{36}", agent))
        root = MEMFS / agent / "memory"
        check(root.resolve() == root and (root / ".git").is_dir(), "MemFS no disponible")
        return root

    def ensure(self, kind="skill"):
        if self.local and (kind == "memory" or not self.notes.exists()):
            if not self.notes.exists():
                with tempfile.TemporaryDirectory(dir=self.notes.parent) as tmp:
                    repo = Path(tmp) / "repo"
                    repo.mkdir(mode=0o700)
                    run(["git", "init", "-q", "-b", "main", "--template="], repo)
                    self.git("commit", "--allow-empty", "-qm", "OpenCode", root=repo)
                    repo.rename(self.notes)
                atomic(self.marker, "1")
            if kind == "memory":
                return
        if not self.root:
            check(not self.agent.exists(), "MemFS no disponible")
            out = run(["letta", "--backend", "local", "agents", "create", "--name",
                       "OpenCode-" + self.key, "--personality", "blank", "--model",
                       "openai/gpt-4o-mini"], self.state)
            agent = json.loads(out)["id"]
            self._root = self.memory(agent)
            atomic(self.agent, agent)

    def git(self, *args, root=None):
        return run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=OpenCode",
                    "-c", "user.email=bridge@localhost", *args], root or self.root)

    def file(self, kind, name):
        check(kind in ("memory", "skill"))
        check(valid_name(name))
        path = self.repository(kind) / "opencode" / kind / (name + ".md")
        check(path.resolve() == path, "Enlace no permitido")
        return path

    def docs(self, kind):
        root = self.repository(kind)
        if not root:
            return {}
        result = {}
        for p in (root / "opencode" / kind).glob("*.md"):
            if not valid_name(p.stem) or p.resolve() != p or not p.is_file():
                continue
            try:
                if kind == "skill" and (disabled_skills() is None or
                                        f"oc-{self.key}-{p.stem}" in disabled_skills()):
                    continue
                if p.stat().st_size <= (36000 if kind == "skill" else 16384):
                    text = p.read_text().strip()
                    if text and not SECRET.search(text):
                        result[p.stem] = text
            except (OSError, UnicodeError):
                continue
        return result

    def skills(self, optional=False):
        result = {}
        base = HERMES / ("hermes-agent/optional-skills" if optional else "skills")
        if not base.is_dir():
            return result
        disabled = disabled_skills()
        if disabled is None:
            return result
        for path in sorted(base.rglob("SKILL.md")):
            if "opencode" in path.relative_to(base).parts[:-1]:
                continue
            try:
                if path.resolve() != path or path.stat().st_size > 512000:
                    continue
                meta = yaml.safe_load(path.read_text().split("\n---", 1)[0])
                name = meta["name"]
                if isinstance(name, str) and name not in disabled and "linux" in (meta.get("platforms") or ["linux"]):
                    result[name] = (skill_text(str(meta["description"]))[:180], path)
            except (OSError, KeyError, TypeError, yaml.YAMLError, UnicodeError):
                continue
        return result

    def index(self, documents):
        cache = self.state / "vectors.json"
        old = load(cache, {})
        texts = {digest(t): t for t in documents.values()}
        new = {k: old[k] for k in texts if k in old}
        missing = [k for k in texts if k not in old]
        if missing:
            new.update(zip(missing, vectores([texts[k] for k in missing])))
        if new.keys() != old.keys():
            atomic(cache, json.dumps(new))
        return new

    def search(self, query, recall=False, offset=None, name=""):
        notes = self.docs("memory")
        if not notes or (recall and not self.cfg["recall"]):
            return []
        if name:
            if name not in notes:
                return []
            return [dict(name=name, text=notes[name], score=1, version=digest(notes[name]))]
        if recall:
            for keys in load(self.state / "groups.json", []):
                for k in keys[1:]:
                    if k in notes and notes[k] == notes.get(keys[0]):
                        del notes[k]
        tokens = words(query)
        scores = {k: len(tokens & words(k + " " + v)) / max(1, len(tokens)) for k, v in notes.items()}
        similarity = {}
        if self.cfg["semantic"] and query and model_ready():
            try:
                vectors = self.index(notes)
                q = next(vectores([query]))
                for k, text in notes.items():
                    cosine = sum(a*b for a, b in zip(q, vectors[digest(text)]))
                    similarity[k] = cosine
                    scores[k] = max(scores[k], cosine)
            except Exception:
                pass
        results, seen = [], set()
        # Short queries often give many notes the same lexical score. Prefer
        # the closest meaning, with a stable name tie-break for pagination.
        for k in sorted(scores, key=lambda k: (-scores[k], -similarity.get(k, 0), k)):
            if query and scores[k] < (0.46 if recall else 0.25):
                continue
            if recall and notes[k].casefold() in seen:
                continue
            seen.add(notes[k].casefold())
            row = {"name": k, "text": notes[k], "score": round(scores[k], 3)}
            if not recall:
                row["version"] = digest(notes[k])
            results.append(row)
        if offset is not None:
            return results[offset:offset + 4]
        return results[:3 if recall else 100]

    def invalidate(self):
        atomic(self.generation, str(time.time_ns()))

    def change(self, kind, name, text, revision=None, expected=None):
        check(kind in ("memory", "skill") and valid_name(name),
              "Usa un nombre de 1 a 37 letras minúsculas, números o guiones")
        if kind == "skill":
            check(self.cfg["learning"] or (text is None and not revision), "Aprendizaje desactivado")
            ident = f"oc-{self.key}-{name}"
            check(ident not in disabled_skills() and name not in disabled_skills(),
                  "Habilidad desactivada en Hermes")
            target = HERMES / "skills/opencode" / ident / "SKILL.md"
            check(target.resolve() == target and (HERMES / "skills").is_dir())
        if text is not None and not revision:
            text = clean(text, 8000 if kind == "skill" else 1000)
            if kind == "skill":
                desc = text.splitlines()[0].lstrip("# ").strip()[:180]
                check(desc and len(text.splitlines()) > 1, "Incluye descripción y pasos verificados")
                text = f"---\nname: {ident}\ndescription: {json.dumps(desc, ensure_ascii=False)}\n---\n\n{text}"
        check(self.repository(kind) or text, "No existe")
        self.ensure(kind)
        root = self.repository(kind)

        def git(*args):
            return self.git(*args, root=root)

        path = self.file(kind, name)
        rel = str(path.relative_to(root))
        check(not git("status", "--porcelain", "--", rel), "Hay cambios pendientes en el repositorio")
        old = path.read_text() if path.exists() else None
        if expected is not None:
            check(expected == (digest(old.strip()) if old is not None else ""),
                  "Otra sesión modificó este elemento. Vuelve a abrirlo antes de editar.")
        if revision:
            check(re.fullmatch("[a-f0-9]{40}", revision))
            text = clean(git("show", revision + ":" + rel), 9000 if kind == "skill" else 1000)
        if text is None:
            check(old, "No existe")
        if kind == "skill":
            check((target.read_text() if target.exists() else None) == old,
                  "Hermes tiene cambios externos: revisa la habilidad")
        if text is not None:
            text += "\n"
        if text == old:
            return "Sin cambios"

        def write(p, content):
            if content is None:
                p.unlink(missing_ok=True)
            else:
                atomic(p, content)

        self.invalidate()
        try:
            write(path, text)
            if kind == "skill":
                write(target, text)
            git("add", "--", rel)
            git("commit", "--only", "-qm", f"OpenCode: {kind}/{name}", "--", rel)
        except Exception:
            write(path, old)
            if kind == "skill":
                write(target, old)
            git("reset", "-q", "HEAD", "--", rel)
            raise
        (self.state / "pending").touch()
        return {"name": name, "revision": git("rev-parse", "HEAD")}

    def call(self, op, name="", text="", kind="memory", revision="", expected=None, offset=None, params=None):
        if op in ("native", "flow", "maintenance", "relay"):
            # -I omits the script directory. Only load our own sibling, never the project.
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            if op == "flow":
                from intelligence import advance
                return advance(self, name, params)
            if op == "relay":
                from relay import incoming
                return incoming(self, name, text)
            if op == "maintenance":
                from intelligence import scan
                return scan(self)
            from native import dispatch
            return dispatch(self, name, {} if params is None else params)
        # Only chat tools pass offset. The panel needs complete lists and
        # access to hidden skills so the user can re-enable them.
        if offset is not None:
            check(op in ("skills", "search", "view", "history") and type(offset) is int and offset >= 0)
        hidden = self.cfg["hidden"]
        if op in ("skills", "view", "visibility") or kind == "skill":
            check(disabled_skills() is not None, "Revisa la configuración de habilidades de Hermes")
        if op == "status":
            skills = self.skills()
            learned = self.docs("skill")
            return dict(hermes=bool(shutil.which("hermes") and (HERMES / "skills").is_dir()
                                    and disabled_skills() is not None),
                        letta=bool(shutil.which("letta")), localMemory=self.local,
                        initialized=bool(self.repository("memory")),
                        memory=len(self.docs("memory")), skills=len((set(skills) | set(learned)) - set(hidden)),
                        learned=len(learned), model=model_ready(), **self.cfg)
        if op == "toggle":
            check(name in ("learning", "recall", "remember", "semantic"))
            self.cfg[name] = not self.cfg[name]
            self.invalidate()
            atomic(self.settings, json.dumps(self.cfg))
            return self.cfg[name]
        if op == "idle":
            if (self.state / "pending").exists():
                notes = self.docs("memory")
                if self.cfg["semantic"] and model_ready():
                    try:
                        self.index(notes)
                    except Exception:
                        pass  # Keep deduplication and lexical search available.
                groups = {}
                for key, note in notes.items():
                    groups.setdefault(digest(note.casefold()), []).append(key)
                atomic(self.state / "groups.json", json.dumps(list(groups.values())))
                try:
                    self.call("maintenance")
                except Exception:
                    pass  # Advisory only. A fresh scan is available from chat.
                (self.state / "pending").unlink()
            return "OK"
        if op in ("recall", "search"):
            check(isinstance(text, str) and len(text) <= 1500)
            if op == "recall":
                return dict(learning=self.cfg["learning"], remember=self.cfg["remember"],
                            project=self.key, generation=self.generation.read_text() if self.generation.exists() else "",
                            notes=self.search(text, True))
            return self.search(text, offset=offset, name=name)
        if op == "skills":
            items = {k: desc for k, (desc, _) in self.skills().items()}
            learned = self.docs("skill")
            # Automatically consolidate identical procedures in chat only.
            # Keep named lookups, panel entries and Git history independent.
            seen = set()
            for key in sorted(learned):
                body = skill_body(learned[key])
                if offset is not None and not name and key not in hidden:
                    if text and not words(text) & words(key + " " + body.split("\n", 1)[0][:180]):
                        continue
                    if body in seen:
                        continue
                    seen.add(body)
                items[key] = body.partition("\n")[0][:180]
            rows = [{"name": k, "text": v, "hidden": k in hidden, "learned": k in learned,
                     **({"version": digest(learned[k])} if k in learned else {})} for k, v in items.items()
                    if (k == name if name else not text or words(text) & words(k + " " + v))]
            if offset is None:
                return rows
            visible = sorted((row for row in rows if not row["hidden"]), key=lambda row: row["name"])
            return visible[offset:offset + 4]
        if op == "view":
            check(name not in hidden, "Habilidad desactivada")
            doc = self.docs("skill").get(name)
            if doc:
                body = skill_body(doc)
            else:
                check(name in (items := self.skills()), "No existe")
                body = skill_text(items[name][1].read_text())
            if offset is None:
                return body[:12000]
            return body[offset:offset+2400] + (
                f"\n[… offset={offset+2400}]" if len(body) > offset+2400 else "")
        if op == "visibility":
            check(any(x["name"] == name for x in self.call("skills")))
            hidden.remove(name) if name in hidden else hidden.append(name)
            atomic(self.settings, json.dumps(self.cfg))
            return name not in hidden
        if op == "history":
            check(not name or valid_name(name))
            result = []
            for category in ("memory", "skill"):
                root = self.repository(category)
                if not root:
                    continue
                path = f"opencode/{category}" + (f"/{name}.md" if name else "")
                entries = self.git("log", "-50", "--format=%ct %H %as %s", "--", path, root=root)
                for entry in entries.splitlines():
                    stamp, _, line = entry.partition(" ")
                    match = re.fullmatch(r"([0-9a-f]{40}) \S+ OpenCode: "+category+r"/([a-z0-9-]+)", line)
                    if match:
                        rev, key = match.groups()
                        if self.git("ls-tree", "--name-only", rev, "--", f"opencode/{category}/{key}.md", root=root):
                            result.append((int(stamp), line))
            result = [line for _, line in sorted(result, key=lambda row: -row[0])[:50]]
            return result if offset is None else result[offset:offset+4]
        if op in ("save", "delete", "restore"):
            if op == "restore":
                if self.local and kind == "memory":
                    revision = load(self.notes / ".git/legacy.json", {}).get(revision, revision)
                check(revision and any(line.startswith(revision+" ") and line.endswith(f" OpenCode: {kind}/{name}")
                                       for line in self.call("history", name=name)))
            elif op == "save":
                check(isinstance(text, str))
            if kind == "skill":
                check(name not in self.skills(), "Nombre reservado por Hermes")
            return self.change(kind, name, None if op == "delete" else text,
                               revision if op == "restore" else None, expected)
        if op == "send":
            check(name in ("telegram", "whatsapp", "discord", "signal", "slack", "email",
                           "matrix", "mattermost", "sms", "bluebubbles", "whatsapp_cloud"))
            text = clean(text, 2000)
            check(not re.search(r"MEDIA:|\[\[(?:as_document|audio_as_voice)\]\]", text, re.I),
                  "Solo se admite texto, sin directivas de adjuntos")
            self.lock.close()  # A slow channel must not block recall or editing.
            run(["hermes", "send", "--to", name, "--json"], self.state, text)
            return "Hermes completó el envío"
        raise ValueError("Acción desconocida")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        payload = json.load(sys.stdin)
        result = Bridge(payload.pop("directory")).call(**payload)
        print(json.dumps({"result": result}, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({"error": str(error) if type(error) is ValueError else type(error).__name__}))
