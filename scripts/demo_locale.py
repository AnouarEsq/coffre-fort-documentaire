"""Démo Windows sur une copie jetable sans .env, clés ni données du dépôt."""
import argparse
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from make_demo_pdfs import build_pdf

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"


@contextmanager
def demo(port):
    pg = Path(os.getenv("PG_BIN", Path.home() / "pgportable" / "bin"))
    php = os.getenv("PHP_BIN") or shutil.which("php")
    if not php or not (pg / "initdb.exe").is_file():
        raise SystemExit("Indiquez PG_BIN (PostgreSQL portable) et placez php dans le PATH.")
    if not 1 <= port <= 65535:
        raise SystemExit("Le port doit être compris entre 1 et 65535.")
    with socket.socket() as probe:
        try:
            probe.bind((HOST, port))
        except OSError:
            raise SystemExit(f"Port {port} occupé. Choisissez par exemple --port 8018.")
        with socket.socket() as free:
            free.bind((HOST, 0))
            pgport = str(free.getsockname()[1])

    with tempfile.TemporaryDirectory(prefix="coffre-jury-") as tmp:
        root = Path(tmp)
        for folder in ("config", "crypto", "src", "public", "scripts", "tests"):
            shutil.copytree(ROOT / folder, root / folder,
                            ignore=shutil.ignore_patterns("keystore", "__pycache__", ".env"))
        for sql in ROOT.glob("schema*.sql"):
            shutil.copyfile(sql, root / sql.name)
        pdf = root / "attestation-jury.pdf"
        pdf.write_bytes(build_pdf("ATTESTATION DE DEPOT", ["Fondation Cheikh Zaid - Simulation",
                        "Reference : JURY-2026-017"], ["Dossier fictif 017", "",
                        "Ce document sert a verifier le parcours de depot et de consultation.",
                        "Aucune donnee de patient."]))
        url = f"http://{HOST}:{port}"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("COFFRE_", "DB_", "PG"))}
        if os.getenv("COFFRE_OPENSSL_BIN"):
            env["COFFRE_OPENSSL_BIN"] = os.environ["COFFRE_OPENSSL_BIN"]
        env.update(DB_HOST=HOST, DB_PORT=pgport, DB_NAME="coffre_jury", DB_USER="jury_app",
                   DB_PASSWORD=secrets.token_hex(24), DB_ADMIN_USER="postgres",
                   DB_ADMIN_PASSWORD=secrets.token_hex(24), APP_DEMO_MODE="1", APP_DEBUG="0",
                   APP_TIMEZONE="Africa/Casablanca", SESSION_NAME="JURY" + secrets.token_hex(6),
                   SESSION_LIFETIME="1800", UPLOAD_MAX_BYTES=str(10 * 1024 * 1024),
                   PYTHON_BIN=sys.executable, PYTHONUTF8="1", PHP_BIN=php, COFFRE_RECETTE=url)
        def run(*args):
            subprocess.run(args, env=env, cwd=root, check=True)

        password = root / "init.pw"
        password.write_text(env["DB_ADMIN_PASSWORD"] + "\n", encoding="ascii")
        run(pg / "initdb.exe", "-D", "pgdata", "-U", "postgres", "--auth=scram-sha-256",
            "--pwfile=init.pw", "--locale=C", "-E", "UTF8", "--no-sync")
        password.unlink()
        pg_ctl = [pg / "pg_ctl.exe", "-D", "pgdata", "-w"]
        run(*pg_ctl, "-l", "postgres.log", "-o", f"-h {HOST} -p {pgport}", "start")
        try:
            run(php, "scripts/init_db.php")
            del env["DB_ADMIN_PASSWORD"]
            run(php, "scripts/seed_demo.php")
            if len(list((root / "storage/encrypted").glob("*.enc"))) != 3:
                raise SystemExit("Préparation incomplète des trois PDF fictifs.")
            (root / "sessions").mkdir()
            (root / "incoming").mkdir()
            server = [php, "-d", f"session.save_path={root / 'sessions'}",
                      "-d", f"upload_tmp_dir={root / 'incoming'}", "-d", "upload_max_filesize=12M",
                      "-d", "post_max_size=13M", "-S", f"{HOST}:{port}", "-t", "public"]
            with (root / "php.log").open("w") as log, subprocess.Popen(
                    server, env=env, cwd=root, stderr=log) as web:
                try:
                    for _ in range(40):
                        if web.poll() is not None:
                            raise RuntimeError("Le serveur PHP s'est arrêté.")
                        try:
                            with urllib.request.urlopen(url + "/login.php", timeout=2) as page:
                                if env["SESSION_NAME"] in page.headers.get("Set-Cookie", ""):
                                    break
                        except OSError:
                            pass
                        time.sleep(.1)
                    else:
                        raise RuntimeError("Connexion PHP non vérifiée.")
                    print(f"\nDémo isolée    {url}\nPDF à déposer\n{pdf}", flush=True)
                    yield root, env
                finally:
                    web.terminate()
                    web.wait()
        finally:
            run(*pg_ctl, "stop", "-m", "fast")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8017)
    parser.add_argument("--tests", action="store_true", help="Exécuter la recette puis arrêter.")
    args = parser.parse_args()
    with demo(args.port) as (root, env):
        if args.tests:
            commands = [["tests/test_crypto.py", "-v"],
                        ["tests/http_security_tests.py", "--base-url", env["COFFRE_RECETTE"]],
                        ["tests/test_parcours.py", "-v"]]
            results = [subprocess.run([sys.executable, *cmd], cwd=root, env=env).returncode
                       for cmd in commands]
            return int(any(results))
        input("Données fictives uniquement. Entrée pour arrêter et effacer cette démo.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
