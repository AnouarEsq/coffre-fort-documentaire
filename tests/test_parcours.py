"""Recette sur données fictives, exclusivement via scripts/demo_locale.py --tests."""
import hashlib
import os
import re
import secrets
import subprocess
import unittest
from pathlib import Path

from http_security_tests import Client, audit_check, csrf_from, login, php_json

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("COFFRE_RECETTE")
PHP = os.getenv("PHP_BIN", "php")
NAME = "attestation-jury.pdf"


def query(sql, *params):
    # Accès CLI à la seule base jetable. Les valeurs restent liées par PDO.
    code = """require 'src/bootstrap.php';
    $stmt = db()->prepare($argv[1]);
    $stmt->execute(array_slice($argv, 2));
    if ($stmt->columnCount()) echo $stmt->fetchColumn();"""
    return subprocess.check_output([PHP, "-r", code, sql, *map(str, params)],
                                   cwd=ROOT, encoding="utf8").strip()


def token(client):
    return csrf_from(client.get("/dashboard.php")[2])


def upload(client, content, name=NAME):
    return client.post_multipart("/upload.php", {"csrf_token": token(client)}, name, content)


@unittest.skipUnless(URL and ROOT.name.startswith("coffre-jury-") and
                     os.getenv("DB_NAME") == "coffre_jury", "Utiliser scripts/demo_locale.py --tests")
class Recette(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pdf = (ROOT / NAME).read_bytes()
        for role in ("agent", "medecin", "auditeur", "admin"):
            client = Client(URL)
            if not login(client, f"{role}@test.com", f"{role.capitalize()}#2026!")[0]:
                raise RuntimeError(f"Connexion impossible pour {role}")
            setattr(cls, role, client)

    def tearDown(self):
        for directory in ("storage/tmp", "storage/uploads", "incoming"):
            self.assertEqual(list((ROOT / directory).iterdir()), [], directory)
        self.assertFalse(list((ROOT / "storage").rglob("*.part")))

    def test_01_parcours_jury(self):
        self.assertEqual(upload(self.agent, self.pdf)[0], 302)
        html = self.agent.get("/dashboard.php")[2].decode()
        doc = int(re.search(r'attestation-jury\.pdf</span>\s*<span class="doc-id">#(\d+)', html)[1])
        info = php_json(PHP, "document_info.php", str(doc))
        path = Path(info["chemin_absolu"])
        blob = path.read_bytes()
        self.assertEqual(blob[:5], b"CFV1\x02")
        self.assertEqual(len(blob), len(self.pdf) + 37)
        self.assertNotIn(b"JURY-2026-017", blob)
        self.assertEqual(blob[9:21].hex(), info["nonce_hex"])
        self.assertEqual(blob[-16:].hex(), info["tag_hex"])
        self.assertEqual(hashlib.sha256(blob).hexdigest(), info["sha256"])
        self.assertEqual(query("""SELECT d.key_id FROM documents d JOIN key_versions k USING(key_id)
            WHERE d.id=? AND k.status='active' AND length(k.wrapped_key)=48""", doc),
                         str(int.from_bytes(blob[5:9], "big")))
        self.assertEqual(self.agent.get(f"/view.php?id={doc}")[0], 403)
        for page, mode in (("view", "inline"), ("download", "attachment")):
            status, headers, body = self.medecin.get(f"/{page}.php?id={doc}")
            self.assertEqual((status, headers["Content-Type"]), (200, "application/pdf"))
            self.assertIn(mode, headers["Content-Disposition"])
            self.assertIn("no-store", headers["Cache-Control"])
            self.assertEqual(body, self.pdf)
        self.assertEqual(self.admin.post("/delete.php", {"id": str(doc), "csrf_token": token(self.admin)})[0], 302)
        self.assertFalse(path.exists())
        self.assertIsNotNone(php_json(PHP, "document_info.php", str(doc))["supprime_le"])
        self.assertEqual(self.medecin.get(f"/view.php?id={doc}")[0], 410)
        audit = self.auditeur.get(f"/audit.php?document_id={doc}")[2].decode()
        rows = re.findall(r"<tr>.*?</tr>", audit.split("<tbody>")[1].split("</tbody>")[0], re.S)
        events = [("UPLOAD","agent"), ("ACCESS_DENIED","agent"), ("VIEW","medecin"),
                  ("DOWNLOAD","medecin"), ("DELETE","admin")]
        self.assertEqual(len(rows), len(events))
        for row, (action, role) in zip(reversed(rows), events):
            for needle in (f">{action}<", role + "@test.com", f">#{doc}<", "127.0.0.1", NAME):
                self.assertIn(needle, row)
        self.assertIn("RBAC", audit)
        print(f"\nJury #{doc} : {len(self.pdf)} -> {len(blob)} octets, SHA-256 {info['sha256']}")
        print("Audit : " + " > ".join(a for a, _ in events))

    def test_02_matrice(self):
        # Les six routes reçoivent une vraie requête, y compris les POST interdits.
        expected = {"agent": (302,403,403,403,403,403), "medecin": (302,200,200,403,403,403),
                    "auditeur": (403,403,403,403,200,403), "admin": (302,200,200,302,200,302)}
        role_id = query("SELECT id FROM roles WHERE nom='agent'")
        name = "matrice.pdf"
        self.assertEqual(upload(self.admin, self.pdf, name)[0], 302)
        doc = query("SELECT id FROM documents WHERE nom_original=?", name)
        for role, statuses in expected.items():
            c = getattr(self, role)
            password = "T!" + secrets.token_hex(10) + "a2"
            email = f"cree-par-{role}@example.org"
            fields = {"email": email, "nom": "Compte fictif", "role_id": role_id,
                      "password": password, "password_confirm": password, "csrf_token": token(c)}
            actual = (upload(c, self.pdf, role + ".pdf")[0], c.get(f"/view.php?id={doc}")[0],
                      c.get(f"/download.php?id={doc}")[0],
                      c.post("/delete.php", {"id": doc, "csrf_token": token(c)})[0],
                      c.get("/audit.php")[0], c.post("/users.php", fields)[0])
            print(f"\n{role} (dépôt, vue, téléchargement, retrait, audit, création) {actual}")
            self.assertEqual(actual, statuses, role)
            self.assertEqual(query("""SELECT count(*) FROM users WHERE email=? AND role_id=?
                AND password_hash LIKE '$2y$12$%'""", email, role_id), "1" if role == "admin" else "0")
        self.assertEqual(self.agent.get("/view.php?id=99999")[0], 403)
        self.assertTrue(audit_check(self.auditeur, "ACCESS_DENIED", "99999")[0])

    def test_03_csrf(self):
        foreign = token(self.medecin)
        for path in ("/logout.php", "/users.php", "/delete.php", "/upload.php"):
            self.assertEqual(self.admin.post(path, {"id": "1", "csrf_token": foreign})[0], 403, path)
        self.assertEqual(self.admin.get("/delete.php?id=1")[0], 405)
        self.assertEqual(self.admin.get("/view.php?id=1")[0], 200)

    def test_04_session(self):
        c = Client(URL)
        c.get("/login.php")
        before = next(iter(c.jar)).value
        self.assertTrue(login(c, "agent@test.com", "Agent#2026!")[0])
        current = next(iter(c.jar))
        self.assertNotEqual(before, current.value)
        self.assertEqual(c.post("/logout.php", {"csrf_token": token(c)})[0], 302)
        self.assertEqual(c.request("GET", "/dashboard.php",
                         headers={"Cookie": f"{current.name}={current.value}"})[0], 302)
        self.assertTrue(login(c, "agent@test.com", "Agent#2026!")[0])
        # Vieillir uniquement l'activité de cette session dans le répertoire isolé.
        subprocess.run([PHP, "-d", f"session.save_path={ROOT / 'sessions'}", "-r",
                        'session_id($argv[1]); session_start(); if (!isset($_SESSION["user"])) exit(1);'
                        '$_SESSION["_last_activity"]=time()-1801; session_write_close();',
                        next(iter(c.jar)).value], check=True)
        self.assertEqual(c.get("/dashboard.php")[0], 302)

    def test_05_validation(self):
        limit = 10 * 1024 * 1024
        before = query("SELECT count(*) FROM documents")
        for name, data, msg in (("vide.pdf", b"", "vide"), ("faux.pdf", b"texte", "Type de fichier"),
                                ("faux.txt", self.pdf, "Type de fichier"),
                                ("grand.pdf", self.pdf.ljust(limit+1), "dépasse")):
            status, _, body = upload(self.agent, data, name)
            self.assertEqual(status, 200)
            self.assertIn(msg, body.decode())
        self.assertEqual(before, query("SELECT count(*) FROM documents"))
        self.assertEqual(upload(self.agent, self.pdf.ljust(limit), "limite.pdf")[0], 302)

    def test_06_echecs_depot(self):
        def snapshot():
            return (set((ROOT / "storage/encrypted").iterdir()),
                    query("SELECT count(*) FROM key_versions"), query("SELECT count(*) FROM documents"),
                    query("SELECT count(*) FROM audit_log WHERE action='UPLOAD'"))
        before = snapshot()
        key = ROOT / "crypto/keystore/master.key"
        backup = key.rename(key.with_suffix(".absent"))
        try:
            self.assertIn("chiffrement du document a échoué", upload(self.agent, self.pdf)[2].decode())
        finally:
            backup.rename(key)
        self.assertEqual(before, snapshot())
        query("ALTER TABLE documents ADD CONSTRAINT recette CHECK (nom_original <> 'rollback.pdf')")
        try:
            self.assertIn("dépôt a échoué", upload(self.agent, self.pdf, "rollback.pdf")[2].decode())
        finally:
            query("ALTER TABLE documents DROP CONSTRAINT recette")
        self.assertEqual(before, snapshot())

    def test_07_tag_sur_copie(self):
        self.assertEqual(upload(self.agent, self.pdf, "source.pdf")[0], 302)
        doc = query("SELECT id FROM documents WHERE nom_original='source.pdf'")
        source = Path(php_json(PHP, "document_info.php", doc)["chemin_absolu"])
        blob = bytearray(source.read_bytes())
        blob[-1] ^= 1
        copy = source.with_name(secrets.token_hex(16) + ".enc")
        copy.write_bytes(blob)
        # Seule la copie reçoit une empreinte cohérente avec le tag altéré.
        other = query("""INSERT INTO documents (nom_original, chemin_chiffre, taille, mime_type,
                         sha256, nonce, tag_auth, uploade_par, key_id)
                         SELECT 'copie.pdf', ?, taille, mime_type, ?, nonce, tag_auth, uploade_par, key_id
                         FROM documents WHERE id=? RETURNING id""",
                      "encrypted/" + copy.name, hashlib.sha256(blob).hexdigest(), doc)
        for page in ("view", "download"):
            status, headers, body = self.medecin.get(f"/{page}.php?id={other}")
            self.assertEqual(status, 409)
            self.assertNotIn("Content-Disposition", headers)
            self.assertNotIn(b"%PDF", body)
            self.assertNotIn(b"JURY-2026-017", body)
        self.assertEqual(query("""SELECT count(*) FROM audit_log WHERE document_id=?
            AND action='ACCESS_DENIED' AND details->>'reason'='INTEGRITY_CHECK_FAILED'
            AND details->>'etape'='controle_python'""", other), "2")
        self.assertEqual(self.medecin.get(f"/view.php?id={doc}")[2], self.pdf)
        print(f"\nCopie #{other} : 409/409, aucun PDF, source #{doc} identique.")

    def test_08_filtres(self):
        page = self.auditeur.get("/dashboard.php")[2].decode()
        self.assertIn("Ouvrir le journal", page)
        self.assertNotIn("déposez votre premier fichier", page)
        status, _, body = self.auditeur.get("/audit.php?action[]=x&ip[]=x&user_id[]=x&document_id[]=x")
        self.assertEqual(status, 200)
        self.assertNotIn(b"Array to string", body)
        self.assertNotIn("Array to string", (ROOT / "php.log").read_text(errors="replace"))


if __name__ == "__main__":
    unittest.main()
