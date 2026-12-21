import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from app.domains.identity.models import (
    Membership,
    MembershipStatus,
    Organization,
    OrganizationRole,
    RefreshSession,
    RefreshTokenFamily,
    User,
)
from app.domains.identity.security import hash_password


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--database-url",
        default=os.getenv(
            "TEST_DATABASE_URL",
            "postgresql+psycopg://nectivra:change-me@localhost:55432/nectivra_atlas",
        ),
    )
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--suffix", default="atlas-e2e")
    return parser.parse_args()


def main():
    args = parse_args()
    engine = create_engine(args.database_url, pool_pre_ping=True)
    prefix = f"e2e-{args.suffix}"
    emails = [
        f"{prefix}-switch@example.com",
        f"{prefix}-b-admin@example.com",
    ]

    with Session(engine) as db:
        fixtures = list(db.scalars(select(User).where(User.email.in_(emails))))
        slugs = [f"org-a-{args.suffix}".lower(), f"org-b-{args.suffix}".lower()]
        db.execute(
            delete(Organization).where(Organization.slug.in_(slugs)),
            execution_options={"synchronize_session": False},
        )
        db.flush()
        db.commit()
        if fixtures:
            ids = [user.id for user in fixtures]
            db.query(RefreshSession).filter(RefreshSession.user_id.in_(ids)).delete(
                synchronize_session=False
            )
            db.query(RefreshTokenFamily).filter(RefreshTokenFamily.user_id.in_(ids)).delete(
                synchronize_session=False
            )
            db.query(Membership).filter(Membership.user_id.in_(ids)).delete(
                synchronize_session=False
            )
            db.query(User).filter(User.id.in_(ids)).delete(synchronize_session=False)
        if args.cleanup and not args.seed:
            db.commit()
            print(json.dumps({"cleaned": emails}))
            return

        password_hash = hash_password("StrongPassword123!")
        switch_user = User(
            email=emails[0],
            password_hash=password_hash,
            first_name="Switch",
            last_name="User",
        )
        b_admin = User(
            email=emails[1],
            password_hash=password_hash,
            first_name="OrgB",
            last_name="Admin",
        )
        db.add_all([switch_user, b_admin])
        db.flush()

        org_a = Organization(
            name=f"Org A {args.suffix}",
            slug=f"org-a-{args.suffix}".lower(),
        )
        org_b = Organization(
            name=f"Org B {args.suffix}",
            slug=f"org-b-{args.suffix}".lower(),
        )
        db.add_all([org_a, org_b])
        db.flush()
        db.add_all(
            [
                Membership(
                    user_id=switch_user.id,
                    organization_id=org_a.id,
                    role=OrganizationRole.ADMINISTRATOR,
                    status=MembershipStatus.ACTIVE,
                ),
                Membership(
                    user_id=switch_user.id,
                    organization_id=org_b.id,
                    role=OrganizationRole.ANALYST,
                    status=MembershipStatus.ACTIVE,
                ),
                Membership(
                    user_id=b_admin.id,
                    organization_id=org_b.id,
                    role=OrganizationRole.ADMINISTRATOR,
                    status=MembershipStatus.ACTIVE,
                ),
            ]
        )
        db.commit()
        print(
            json.dumps(
                {
                    "password": "StrongPassword123!",
                    "switch_email": switch_user.email,
                    "org_b_admin_email": b_admin.email,
                    "org_a_id": str(org_a.id),
                    "org_b_id": str(org_b.id),
                }
            )
        )


if __name__ == "__main__":
    main()
