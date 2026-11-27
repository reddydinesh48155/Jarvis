"""NOVA Management CLI for administrative bootstrapping and maintenance."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import os
import sys
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import setup_logging
from app.core.security import hash_password
from app.db.models import KnowledgeChunk, KnowledgeDocument, User
from app.db.session import SessionLocal

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("nova.cli")


async def create_admin_cmd(email: str, password: str) -> None:
    """Bootstrap or promote an administrative user account."""
    clean_email = email.strip().lower()
    if not clean_email or "@" not in clean_email:
        logger.error("Invalid email address: %s", email)
        sys.exit(1)

    if len(password) < 8:
        logger.error("Password must be at least 8 characters.")
        sys.exit(1)

    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == clean_email))
        hashed = hash_password(password)

        if user is None:
            user = User(
                email=clean_email,
                hashed_password=hashed,
                role="admin",
                desktop_actions_enabled=True,
                wake_word_enabled=False,
            )
            db.add(user)
            await db.commit()
            logger.info("Successfully created admin account: %s", clean_email)
        else:
            user.role = "admin"
            user.hashed_password = hashed
            user.failed_login_attempts = 0
            user.locked_until = None
            await db.commit()
            logger.info("Successfully promoted existing user to admin: %s", clean_email)


async def reindex_cmd() -> None:
    """Reindex all RAG documents using the currently configured embedding provider."""
    from app.rag.embeddings import get_default_embedding_provider
    from app.rag.service import RAGService

    provider = get_default_embedding_provider()
    logger.info(
        "Starting RAG reindex using provider '%s' (dimension=%d)...",
        settings.rag_embedding_provider,
        provider.dimension,
    )

    async with SessionLocal() as db:
        # Check current document count
        docs = (await db.scalars(select(KnowledgeDocument))).all()
        logger.info("Found %d documents to reindex.", len(docs))
        service = RAGService(embedding_provider=provider, session_factory=SessionLocal)

        for doc in docs:
            logger.info("Reindexing document '%s' (id=%s)...", doc.filename, doc.id)
            chunks = (
                await db.scalars(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id))
            ).all()
            if not chunks:
                continue

            texts = [c.content for c in chunks]
            vectors = await provider.embed(texts)
            for chunk, vec in zip(chunks, vectors):
                chunk.embedding = vec
            await db.commit()

        logger.info("RAG reindex completed successfully.")


def main() -> None:
    parser = argparse.ArgumentParser(description="NOVA Administrative CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # create-admin
    admin_parser = subparsers.add_parser("create-admin", help="Create or promote an admin account")
    admin_parser.add_argument("--email", required=True, help="Admin email address")
    admin_parser.add_argument(
        "--password",
        required=False,
        default=None,
        help="Admin password (deprecated: prefer interactive prompt or ADMIN_PASSWORD env var)",
    )

    # reindex
    subparsers.add_parser("reindex", help="Reindex RAG document embeddings")

    args = parser.parse_args()

    if args.command == "create-admin":
        password = args.password
        if password is not None:
            logger.warning(
                "[SECURITY WARNING] Passing --password via CLI argument may expose secrets in shell history "
                "and process lists. Prefer an interactive prompt or the ADMIN_PASSWORD environment variable."
            )
        else:
            password = os.environ.get("ADMIN_PASSWORD")
            if not password:
                try:
                    password = getpass.getpass("Admin password: ")
                except (EOFError, KeyboardInterrupt):
                    logger.error("Aborted password prompt.")
                    sys.exit(1)

        if not password or len(password) < 8:
            logger.error("Password must be at least 8 characters.")
            sys.exit(1)

        asyncio.run(create_admin_cmd(args.email, password))
    elif args.command == "reindex":
        asyncio.run(reindex_cmd())


if __name__ == "__main__":
    main()

