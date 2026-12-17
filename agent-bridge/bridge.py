"""Project-scoped OpenCode adapter for local Letta MemFS and Hermes skills."""
import fcntl
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata

import yaml

HOME = Path.home()
DATA = HOME / ".local/share/agent-bridge"
MODEL = DATA / "model"
HERMES = HOME / ".hermes"
MEMFS = HOME / ".letta/lc-local-backend/memfs"
SECRET = re.compile(
    r"(?i)-----BEGIN .*PRIVATE KEY|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA)[\w-]{12,}"
    r"|(?:password|contraseña|secret|token|api[_-]?key|authorization)\s*[:=]\s*\S+"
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


def run(args, cwd, text=None):
    env = {k: v for k, v in os.environ.items() if k in ("HOME", "PATH", "LANG", "TMPDIR")}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               HERMES_HOME=str(HERMES))
    out = subprocess.run(args, cwd=cwd, input=text or "", capture_output=True, text=True,
                         env=env, timeout=25)
    check(not out.returncode, f"{args[0]}: operación fallida ({out.returncode})")
    return out.stdout.strip()


def clean(text, limit):
    check(isinstance(text, str) and 0 < len(text.strip()) <= limit and "\0" not in text)
    check(not SECRET.search(text), "Posible secreto: no se guardó ni se envió")
    return text.strip()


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
    return set(re.findall(r"[\w-]{3,}", plain)) - set("las los para con una del que como por este".split())


class Bridge:
    def __init__(self, directory):
        project = Path(directory).resolve(strict=True)
        check(project.is_dir())
        self.key = digest(str(project))[:16]
        self.state = DATA / "projects" / self.key
        self.state.mkdir(parents=True, exist_ok=True)
        self.lock = (self.state / "lock").open("a")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.settings = self.state / "settings.json"
        self.cfg = {"recall": True, "learning": True, "remember": True, "semantic": True, "hidden": [],
                    **load(self.settings, {})}
        self.agent = self.state / "agent"
        self.root = self.memory(self.agent.read_text()) if self.agent.exists() else None

    def memory(self, agent):
        check(re.fullmatch(r"agent-local-[0-9a-f-]{36}", agent))
        root = MEMFS / agent / "memory"
        check(root.resolve() == root and (root / ".git").is_dir(), "MemFS no disponible")
        return root

    def ensure(self):
        if not self.root:
            out = run(["letta", "--backend", "local", "agents", "create", "--name",
                       "OpenCode-" + self.key, "--personality", "blank", "--model",
                       "openai/gpt-4o-mini"], self.state)
            agent = json.loads(out)["id"]
            self.root = self.memory(agent)
            atomic(self.agent, agent)

    def git(self, *args):
        return run(["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=OpenCode",
                    "-c", "user.email=bridge@localhost", *args], self.root)

    def file(self, kind, name):
        check(kind in ("memory", "skill"))
        check(isinstance(name, str) and re.fullmatch("[a-z0-9][a-z0-9-]{0,36}", name))
        path = self.root / "opencode" / kind / (name + ".md")
        check(path.resolve() == path, "Enlace no permitido")
        return path

    def docs(self, kind):
        if not self.root:
            return {}
        return {p.stem: p.read_text().strip() for p in
                (self.root / "opencode" / kind).glob("*.md")
                if p == self.file(kind, p.stem) and p.stat().st_size <= 16384}

    def skills(self):
        result = {}
        base = HERMES / "skills"
        if not base.is_dir():
            return result
        config = HERMES / "config.yaml"
        prefs = (yaml.safe_load(config.read_text()) or {}).get("skills", {}) if config.exists() else {}
        disabled = set(prefs.get("disabled") or []) | set((prefs.get("platform_disabled") or {}).get("cli") or [])
        for path in sorted(base.rglob("SKILL.md")):
            if path.resolve() != path or path.stat().st_size > 512000:
                continue
            if "opencode" in path.relative_to(base).parts[:-1]:
                continue
            try:
                meta = yaml.safe_load(path.read_text().split("---", 2)[1])
                name = meta["name"]
                if name not in disabled and "linux" in (meta.get("platforms") or ["linux"]):
                    result[name] = (str(meta["description"])[:180], path)
            except (IndexError, KeyError, TypeError, yaml.YAMLError, UnicodeError):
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

    def search(self, query, recall=False):
        notes = self.docs("memory")
        if not notes or (recall and not self.cfg["recall"]):
            return []
        if recall:
            for keys in load(self.state / "groups.json", []):
                for k in keys[1:]:
                    if k in notes and notes[k] == notes.get(keys[0]):
                        del notes[k]
        tokens = words(query)
        scores = {k: len(tokens & words(k + " " + v)) / max(1, len(tokens)) for k, v in notes.items()}
        if self.cfg["semantic"] and query and MODEL.is_dir():
            try:
                vectors = self.index(notes)
                q = next(vectores([query]))
                for k, text in notes.items():
                    cosine = sum(a*b for a, b in zip(q, vectors[digest(text)]))
                    scores[k] = max(scores[k], cosine)
            except Exception:
                pass
        results, seen = [], set()
        for k in sorted(scores, key=scores.get, reverse=True):
            if query and scores[k] < (0.46 if recall else 0.25):
                continue
            if recall and notes[k].casefold() in seen:
                continue
            seen.add(notes[k].casefold())
            results.append({"name": k, "text": notes[k], "score": round(scores[k], 3)})
        return results[:3 if recall else 100]

    def change(self, kind, name, text, revision=None):
        check(kind in ("memory","skill"))
        if text and not revision:
            clean(text, 8000 if kind == "skill" else 1000)
        check(self.root or text, "No existe")
        self.ensure()
        path = self.file(kind, name)
        rel = str(path.relative_to(self.root))
        check(not self.git("status", "--porcelain", "--", rel), "Hay cambios pendientes en MemFS")
        old = path.read_text() if path.exists() else None
        if revision:
            check(re.fullmatch("[a-f0-9]{40}", revision))
            text = self.git("show", revision + ":" + rel)
        if text is not None:
            text = clean(text, 8000 if kind == "skill" else 1000)
        else:
            check(old, "No existe")
        if kind == "skill":
            check(self.cfg["learning"] or text is None, "Aprendizaje desactivado")
            ident = f"oc-{self.key}-{name}"
            target = HERMES / "skills/opencode" / ident / "SKILL.md"
            check(target.resolve() == target and (HERMES / "skills").is_dir())
            check((target.read_text() if target.exists() else None) == old,
                  "Hermes tiene cambios externos: revisa la habilidad")
            if text and not revision:
                desc = text.splitlines()[0].lstrip("# ").strip()[:180]
                check(desc and len(text.splitlines()) > 1, "Incluye descripción y pasos verificados")
                text = f"---\nname: {ident}\ndescription: {json.dumps(desc, ensure_ascii=False)}\n---\n\n{text}"
        if text is not None:
            text += "\n"
        if text == old:
            return "Sin cambios"

        def write(p, content):
            if content is None:
                p.unlink(missing_ok=True)
            else:
                atomic(p, content)

        try:
            write(path, text)
            if kind == "skill":
                write(target, text)
            self.git("add", "--", rel)
            self.git("commit", "--only", "-qm", f"OpenCode: {kind}/{name}", "--", rel)
        except Exception:
            write(path, old)
            if kind == "skill":
                write(target, old)
            self.git("reset", "-q", "HEAD", "--", rel)
            raise
        (self.state / "pending").touch()
        return {"name": name, "revision": self.git("rev-parse", "HEAD")}

    def call(self, op, name="", text="", kind="memory", revision=""):
        hidden = self.cfg["hidden"]
        if op == "status":
            skills = self.skills()
            learned = self.docs("skill")
            return dict(hermes=bool(shutil.which("hermes") and (HERMES / "skills").is_dir()),
                        letta=bool(shutil.which("letta")), initialized=bool(self.root),
                        memory=len(self.docs("memory")), skills=len((set(skills) | set(learned)) - set(hidden)),
                        learned=len(learned), model=(MODEL / "model_quantized.onnx").exists(), **self.cfg)
        if op == "toggle":
            check(name in ("learning", "recall", "remember", "semantic"))
            self.cfg[name] = not self.cfg[name]
            atomic(self.settings, json.dumps(self.cfg))
            return self.cfg[name]
        if op == "idle":
            if (self.state / "pending").exists():
                notes = self.docs("memory")
                if self.cfg["semantic"]:
                    self.index(notes)
                groups = {}
                for key, note in notes.items():
                    groups.setdefault(digest(note.casefold()), []).append(key)
                atomic(self.state / "groups.json", json.dumps(list(groups.values())))
                (self.state / "pending").unlink()
            return "OK"
        if op in ("recall", "search"):
            check(isinstance(text, str) and len(text) <= 1500)
            if op == "recall":
                return dict(learning=self.cfg["learning"], remember=self.cfg["remember"],
                            notes=self.search(text, True))
            return self.search(text)
        if op == "skills":
            items = {k: desc for k, (desc, _) in self.skills().items()}
            learned = self.docs("skill")
            for key, doc in learned.items():
                items[key] = doc.split("---", 2)[-1].strip().splitlines()[0]
            return [{"name": k, "text": v, "hidden": k in hidden, "learned": k in learned} for k, v in items.items()
                    if not text or words(text) & words(k + " " + v)]
        if op == "view":
            check(name not in hidden, "Habilidad desactivada")
            doc = self.docs("skill").get(name)
            if doc:
                return doc.split("---", 2)[-1].strip()
            check(name in (items := self.skills()), "No existe")
            return items[name][1].read_text()[:12000]
        if op == "visibility":
            check(any(x["name"] == name for x in self.call("skills")))
            hidden.remove(name) if name in hidden else hidden.append(name)
            atomic(self.settings, json.dumps(self.cfg))
            return name not in hidden
        if op == "history":
            if not self.root:
                return []
            entries = self.git("log", "-50", "--format=%H %as %s", "--", "opencode")
            result = []
            for line in entries.splitlines():
                match = re.fullmatch(r"([0-9a-f]{40}) \S+ OpenCode: (memory|skill)/([a-z0-9-]+)", line)
                if match:
                    rev, category, key = match.groups()
                    if self.git("ls-tree","--name-only",rev,"--",f"opencode/{category}/{key}.md"):
                        result.append(line)
            return result
        if op in ("save", "delete", "restore"):
            if op == "restore":
                check(revision and any(line.startswith(revision+" ") for line in self.call("history")))
            if kind == "skill":
                check(name not in self.skills(), "Nombre reservado por Hermes")
            return self.change(kind, name, None if op == "delete" else text,
                               revision if op == "restore" else None)
        if op == "send":
            check(name in ("telegram", "whatsapp", "discord", "signal", "slack"))
            run(["hermes", "send", "--to", name], self.state, clean(text, 2000))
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
