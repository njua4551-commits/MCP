"""Private local migration. Dry-run by default. No model, network or Letta CLI."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from contextlib import ExitStack

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bridge import DATA, HOME, atomic, check, clean, valid_name

MEMFS = HOME / ".letta/lc-local-backend/memfs"


def git(repo, *args, data=b""):
    return subprocess.run(
        ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
         "-c", "user.name=OpenCode", "-c", "user.email=bridge@localhost", *args],
        env=dict(PATH="/usr/bin", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                 GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1", GIT_ALLOW_PROTOCOL=""),
        cwd=repo, input=data, capture_output=True, check=True, timeout=30).stdout


def snapshots(repo, prefix):
    records = git(repo, "log", "--reverse", "--format=%H %at %ct %s", "HEAD", "--", prefix)
    rows = {}
    for record in records.decode().splitlines():
        rev, details = record.split(" ", 1)
        check(re.fullmatch(r"\d+ \d+ OpenCode: %s/[a-z0-9-]+" % prefix.split("/")[-1], details), "Revisión inesperada")
        tree = git(repo, "ls-tree", "-r", rev, "--", prefix)
        rows[rev] = (details, tree)
    return rows


def copy_memory(src, dst, kind):
    prefix = "opencode/" + kind
    check(src.resolve() == src and (src / ".git").is_dir() and not (src / ".git").is_symlink())
    check(not git(src, "status", "--porcelain", "--ignored", "--", prefix), "Cambios sin registrar")
    check(not git(src, "rev-list", "--merges", "HEAD"), "Historial no lineal")
    before = snapshots(src, prefix)
    check(set(git(src, "rev-list", "--all", "--", prefix).decode().splitlines()) == before.keys())
    seen = set()
    for _, tree in before.values():
        for row in tree.decode().splitlines():
            meta, path = row.split("\t")
            check(meta.startswith("100644 blob ") and path.startswith(prefix+"/"))
            name = path[len(prefix)+1:]
            check(name.endswith(".md") and valid_name(name[:-3]))
            oid = meta.split()[-1]
            if oid not in seen:
                clean(git(src, "cat-file", "blob", oid).decode(), 9000 if kind == "skill" else 1000)
                seen.add(oid)
    dst.mkdir(mode=0o700)
    git(dst, "init", "-q", "-b", "main", "--template=")
    if before:
        stream = git(src, "fast-export", "HEAD", "--", prefix)
        git(dst, "fast-import", "--quiet", data=stream)
        git(dst, "reset", "--hard", "main")
    else:
        git(dst, "commit", "--allow-empty", "-qm", "OpenCode")
    after = snapshots(dst, prefix)
    check(list(before.values()) == list(after.values()), "Diferencias en el historial")
    check(max(1, len(after)) == int(git(dst, "rev-list", "--count", "HEAD")))
    git(dst, "fsck", "--full", "--strict")
    files = git(src, "ls-files", "--", prefix).decode().splitlines()
    check(files == git(dst, "ls-files").decode().splitlines())
    for rel in files:
        check((src / rel).resolve() == src / rel and (src / rel).read_bytes() == (dst / rel).read_bytes())
        os.chmod(dst / rel, 0o600)
        stat = (src / rel).stat()
        os.utime(dst / rel, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    atomic(dst / ".git/legacy.json", json.dumps(dict(zip(before, after))))
    return len(files), len(after)


def migrate(apply=False, kind="memory"):
    check(kind in ("skill", "memory"))
    prefix = "opencode/" + kind
    dest = DATA / (kind + "-v1")
    check(DATA.resolve() == DATA and (DATA / "projects").resolve() == DATA / "projects")
    with ExitStack() as stack:
        gate = os.open(DATA, os.O_DIRECTORY | os.O_RDONLY)
        stack.callback(os.close, gate)
        fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(not dest.exists() and not dest.is_symlink(), "Destino ya existente; no se sobrescribe")
        stage = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=DATA))) / "memory"
        stage.mkdir(mode=0o700)
        sources = {}
        for state in sorted((DATA / "projects").iterdir()):
            check(state.resolve() == state and re.fullmatch("[0-9a-f]{16}", state.name))
            lock = stack.enter_context((state / "lock").open("r"))
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check(not (state / ("local-" + kind)).exists(), "Recuperar el almacén existente")
            agent = state / "agent"
            if not agent.exists():
                continue
            check(not agent.is_symlink())
            ident = agent.read_text()
            check(re.fullmatch("agent-local-[0-9a-f-]{36}", ident))
            src = MEMFS / ident / "memory"
            check(src.resolve() == src and (src / ".git").is_dir() and not (src / ".git").is_symlink())
            sources[state] = (src, git(src, "rev-parse", "HEAD"))
            count, versions = copy_memory(src, stage / state.name, kind)
            print(f"{count} {kind}, {versions} revisiones")
        for src, head in sources.values():
            check(head == git(src, "rev-parse", "HEAD") and
                  not git(src, "status", "--porcelain", "--ignored", "--", prefix))
        if apply:
            stage.rename(dest)
            for state in sources:
                atomic(state / ("local-" + kind), "1")
        print("Activado" if apply else "Simulación OK")


if __name__ == "__main__":
    os.umask(0o077)
    check(sys.argv[1:] in ([], ["--apply"], ["--skills"], ["--skills", "--apply"]))
    migrate("--apply" in sys.argv, "skill" if "--skills" in sys.argv else "memory")
