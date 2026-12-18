import sys
from getpass import getpass

from sqlalchemy import select

from meridian.accounts import Account, Store, ph, record, reset_code
from meridian.auth import Mail, Register


def main(action):
    email = str(Mail(email=input("Account email: ").strip()).email).lower()
    with Store.begin() as db:
        u = db.scalar(select(Account).where(Account.email == email).with_for_update())
        if action == "recover":
            if not u or not u.active:
                raise SystemExit("Unknown or disabled account")
            record(db, None, "local recovery", u.id)
            print("Single-use code (15 minutes)", reset_code(db, u.id))
        elif action == "admin":
            if u:
                raise SystemExit("Use a new email for a dedicated administrator")
            name = input("Display name: ")
            password = getpass("New password (12-128 characters): ")
            if password != getpass("Confirm password: "):
                raise SystemExit("Passwords differ")
            data = Register(name=name, email=email, password=password)
            u = Account(
                name=data.name, email=email, password=ph.hash(password), admin=True
            )
            db.add(u)
            db.flush()
            record(db, None, "local administrator created", u.id)
        else:
            raise SystemExit("Choose admin or recover")


if __name__ == "__main__":
    main(sys.argv[1])
