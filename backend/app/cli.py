"""Operational commands.

python -m app.cli create-admin --email you@example.com --name "Your Name" [--role super_admin]
python -m app.cli relay-outbox           # process pending domain events once
python -m app.cli seed-demo              # demo accounts, catalogue and orders (development only)
"""

import argparse
import asyncio
import getpass
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.db import SessionLocal
from app.core.security import hash_password
from app.modules.identity.models import CustomerProfile, Role, User
from app.modules.identity.schemas import validate_password_strength


async def create_admin(email: str, name: str, role_code: str, password: str) -> None:
    async with SessionLocal() as session:
        role = await session.scalar(select(Role).where(Role.code == role_code))
        if role is None or not role.is_staff:
            raise SystemExit(f"Unknown staff role: {role_code}")
        user = await session.scalar(select(User).where(User.email == email.lower()))
        if user:
            if role not in user.roles:
                user.roles.append(role)
            print(f"Granted {role_code} to existing user {email}")
        else:
            user = User(
                email=email.lower(),
                full_name=name,
                password_hash=hash_password(password),
                email_verified_at=datetime.now(UTC),
                roles=[role],
            )
            session.add(user)
            await session.flush()
            session.add(CustomerProfile(user_id=user.id))
            print(f"Created {role_code} {email}")
        await session.commit()


async def relay_outbox() -> None:
    from app.events.bus import relay_once

    n = await relay_once(SessionLocal, limit=500)
    print(f"Processed {n} events")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ca = sub.add_parser("create-admin")
    ca.add_argument("--email", required=True)
    ca.add_argument("--name", default="Administrator")
    ca.add_argument("--role", default="super_admin")
    ca.add_argument("--password", help="omit to be prompted")
    sub.add_parser("relay-outbox")
    sub.add_parser("seed-demo")
    args = parser.parse_args()

    if args.cmd == "create-admin":
        password = args.password or getpass.getpass("Password: ")
        validate_password_strength(password)
        asyncio.run(create_admin(args.email, args.name, args.role, password))
    elif args.cmd == "relay-outbox":
        asyncio.run(relay_outbox())
    elif args.cmd == "seed-demo":
        from app.demo_seed import seed_demo

        asyncio.run(seed_demo())


if __name__ == "__main__":
    main()
