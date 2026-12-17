"""관리자 계정 또는 시연용 일반 계정 생성. 비밀번호는 입력 시 화면에 표시되지 않음."""
import argparse
import getpass
import os
import sqlite3
from app import ROOT, Credentials, init_db, transaction, password_hash

parser = argparse.ArgumentParser()
parser.add_argument("username")
parser.add_argument("--role", choices=["admin","user"], default="admin")
args=parser.parse_args()
password=getpass.getpass("비밀번호(8자 이상): ")
if password!=getpass.getpass("비밀번호 확인: "):
    raise SystemExit("비밀번호 불일치")
form=Credentials(username=args.username,password=password)
path=os.getenv("DB_PATH",str(ROOT/"data"/"commission.db"))
init_db(path)
try:
    with transaction(path) as db:
        db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",(form.username,password_hash(form.password),args.role))
except sqlite3.IntegrityError:
    raise SystemExit("이미 존재하는 아이디입니다.")
print(f"{args.role} 계정 생성 완료: {args.username}")
