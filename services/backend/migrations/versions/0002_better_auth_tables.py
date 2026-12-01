"""Create Better Auth PostgreSQL tables including JWKS storage.

Revision ID: 0002_better_auth_tables
Revises: 0001_enable_pgvector
Create Date: 2026-12-01 18:32:00+00:00

"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002_better_auth_tables"
down_revision: str | Sequence[str] | None = "0001_enable_pgvector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "user" (
            "id" text NOT NULL PRIMARY KEY,
            "name" text NOT NULL,
            "email" text NOT NULL UNIQUE,
            "emailVerified" boolean NOT NULL,
            "image" text,
            "createdAt" timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL,
            "updatedAt" timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL
        );
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "session" (
            "id" text NOT NULL PRIMARY KEY,
            "expiresAt" timestamptz NOT NULL,
            "token" text NOT NULL UNIQUE,
            "createdAt" timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL,
            "updatedAt" timestamptz NOT NULL,
            "ipAddress" text,
            "userAgent" text,
            "userId" text NOT NULL REFERENCES "user" ("id") ON DELETE CASCADE
        );
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "account" (
            "id" text NOT NULL PRIMARY KEY,
            "accountId" text NOT NULL,
            "providerId" text NOT NULL,
            "userId" text NOT NULL REFERENCES "user" ("id") ON DELETE CASCADE,
            "accessToken" text,
            "refreshToken" text,
            "idToken" text,
            "accessTokenExpiresAt" timestamptz,
            "refreshTokenExpiresAt" timestamptz,
            "scope" text,
            "password" text,
            "createdAt" timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL,
            "updatedAt" timestamptz NOT NULL
        );
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "verification" (
            "id" text NOT NULL PRIMARY KEY,
            "identifier" text NOT NULL,
            "value" text NOT NULL,
            "expiresAt" timestamptz NOT NULL,
            "createdAt" timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL,
            "updatedAt" timestamptz DEFAULT CURRENT_TIMESTAMP NOT NULL
        );
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS "jwks" (
            "id" text NOT NULL PRIMARY KEY,
            "publicKey" text NOT NULL,
            "privateKey" text NOT NULL,
            "createdAt" timestamptz NOT NULL,
            "expiresAt" timestamptz,
            "alg" text,
            "crv" text
        );
        """
    )
    op.execute('CREATE INDEX IF NOT EXISTS "session_userId_idx" ON "session" ("userId");')
    op.execute('CREATE INDEX IF NOT EXISTS "account_userId_idx" ON "account" ("userId");')
    op.execute(
        'CREATE INDEX IF NOT EXISTS "verification_identifier_idx" ON "verification" ("identifier");'
    )


def downgrade() -> None:
    op.execute('DROP INDEX IF EXISTS "verification_identifier_idx";')
    op.execute('DROP INDEX IF EXISTS "account_userId_idx";')
    op.execute('DROP INDEX IF EXISTS "session_userId_idx";')
    op.execute('DROP TABLE IF EXISTS "jwks";')
    op.execute('DROP TABLE IF EXISTS "verification";')
    op.execute('DROP TABLE IF EXISTS "account";')
    op.execute('DROP TABLE IF EXISTS "session";')
    op.execute('DROP TABLE IF EXISTS "user";')
