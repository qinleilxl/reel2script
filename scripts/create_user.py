"""Invite-only bootstrap; password is entered interactively, never passed on command line."""

import getpass
import sys
from sqlalchemy import select
from app.db import session_factory
from app.models.tables import User
from app.auth.service import hasher

email = (sys.argv[1] if len(sys.argv) > 1 else input("内部账户邮箱: ")).strip().lower()
password = getpass.getpass("设置密码（至少 12 位）: ")
if len(password) < 12:
    raise SystemExit("密码至少 12 位")
if password != getpass.getpass("再次输入: "):
    raise SystemExit("密码不一致")
with session_factory()() as db:
    if db.scalar(select(User).where(User.email == email)):
        raise SystemExit("用户已存在；拒绝隐式覆盖密码")
    db.add(User(email=email, password_hash=hasher.hash(password)))
    db.commit()
print("内部账户已创建")
