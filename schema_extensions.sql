-- ============================================================
-- Extensions non destructives du schéma fourni
-- ============================================================
-- Le retrait d'un document est LOGIQUE : on conserve la ligne documents
-- afin que les entrées audit_log (clé étrangère document_id) restent valides
-- et que le journal demeure strictement append-only. Le fichier .enc est,
-- lui, effacé du stockage.

ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS supprime_le TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_documents_actifs
    ON documents (created_at DESC)
    WHERE supprime_le IS NULL;

COMMENT ON COLUMN documents.supprime_le IS
    'Date de retrait logique. NULL = document actif. Le fichier chiffre est efface au retrait.';

-- ------------------------------------------------------------------
-- Gestion des clés par document (DEK / KEK)
-- Chaque document peut posseder sa propre cle de chiffrement (DEK),
-- enveloppee par la cle maitre (KEK). La table key_versions stocke
-- la DEK enveloppee (wrapped_key) liee a un key_id.
-- ------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS key_versions (
    id          SERIAL PRIMARY KEY,
    key_id      INT UNIQUE NOT NULL,               -- identifie la cle dans l'en-tete .enc v2
    wrapped_key BYTEA NOT NULL,                     -- DEK chiffree par la KEK (cle maitre)
    nonce_wrap  CHAR(24) NOT NULL,                  -- nonce de l'enveloppe DEK (hex, 12 octets)
    created_at  TIMESTAMPTZ DEFAULT now(),
    status      VARCHAR(20) NOT NULL DEFAULT 'active' -- active | revoked | rotated
);

CREATE INDEX IF NOT EXISTS idx_key_versions_key_id ON key_versions(key_id);
CREATE INDEX IF NOT EXISTS idx_key_versions_status ON key_versions(status);

COMMENT ON TABLE key_versions IS
    'Catalogue des clefs de document (DEK) enveloppees par la cle maitre (KEK).';
COMMENT ON COLUMN key_versions.key_id IS
    'Identifiant de cle stocke dans l en-tete du fichier .enc (version 2).';
COMMENT ON COLUMN key_versions.wrapped_key IS
    'Cle de document (DEK) enveloppee par la cle maitre (AES-256-GCM).';
COMMENT ON COLUMN key_versions.status IS
    'Statut du cycle de vie de la cle : active, revokee ou retiree (rotation).';

-- Colonne key_id sur documents pour lier chaque document a sa cle de chiffrement
ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS key_id INT;

COMMENT ON COLUMN documents.key_id IS
    'Identifiant de la cle de chiffrement utilisee pour ce document (table key_versions). NULL = cle maitre directe (mode v1).';
