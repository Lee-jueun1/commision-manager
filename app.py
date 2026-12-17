import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import jwt
from fastapi import FastAPI, Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

ROOT = Path(__file__).resolve().parent
PRICES = {"poster": 7000, "wallpaper": 10000, "pixel": 15000}
STATES = {"accept": ("pending", "accepted"), "reject": ("pending", "rejected"),
          "complete": ("accepted", "completed"), "cancel": ("pending", "cancelled")}

def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000)
    return f"{salt}:{digest.hex()}"

def password_ok(password, stored):
    return hmac.compare_digest(password_hash(password, stored.split(":")[0]), stored)

def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db

@contextmanager
def transaction(path):
    db = connect(path)
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()

def init_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with transaction(path) as db:
        for sql in [
            """CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('user','admin')))""",
            """CREATE TABLE IF NOT EXISTS requests(
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                kind TEXT NOT NULL CHECK(kind IN ('poster','wallpaper','pixel')),
                title TEXT NOT NULL, description TEXT NOT NULL, price INTEGER NOT NULL CHECK(price>0),
                status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','completed','cancelled')),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""",
            """CREATE UNIQUE INDEX IF NOT EXISTS one_active_kind
                ON requests(user_id,kind) WHERE status IN ('pending','accepted')""",
            """CREATE TABLE IF NOT EXISTS history(
                id INTEGER PRIMARY KEY, request_id INTEGER NOT NULL REFERENCES requests(id),
                actor_id INTEGER NOT NULL REFERENCES users(id), action TEXT NOT NULL,
                before_status TEXT, after_status TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"""
        ]:
            db.execute(sql)

class Credentials(BaseModel):
    username: str = Field(min_length=3, max_length=30, pattern=r"^[a-zA-Z0-9_]+$")
    password: str = Field(min_length=8, max_length=128)

class RequestForm(BaseModel):
    kind: Literal["poster","wallpaper","pixel"]
    title: str = Field(min_length=1,max_length=80)
    description: str = Field(min_length=1,max_length=1000)

    @field_validator("title","description",mode="before")
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value,str) else value

class Action(BaseModel):
    action: Literal["accept","reject","complete","cancel"]

def audit(db, request_id, actor_id, action, before, after):
    db.execute("INSERT INTO history(request_id,actor_id,action,before_status,after_status) VALUES(?,?,?,?,?)",
               (request_id,actor_id,action,before,after))

def create_app(db_path=None, secret=None):
    path = str(db_path or os.getenv("DB_PATH", ROOT / "data" / "commission.db"))
    secret = secret or os.getenv("JWT_SECRET")
    if not secret or len(secret) < 32:
        raise RuntimeError("JWT_SECRET 환경변수에 32자 이상의 무작위 문자열을 설정하세요.")
    init_db(path)
    app = FastAPI(title="Commission Manager", version="1.0")
    bearer = HTTPBearer(auto_error=False)

    def current_user(auth: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not auth:
            raise HTTPException(401, "로그인이 필요합니다.")
        try:
            claim = jwt.decode(auth.credentials, secret, algorithms=["HS256"], options={"require":["exp","sub","iat"]})
            uid = int(claim["sub"])
        except (jwt.InvalidTokenError, ValueError, TypeError):
            raise HTTPException(401, "로그인 정보가 만료되었거나 올바르지 않습니다.")
        with transaction(path) as db:
            user = db.execute("SELECT id,username,role FROM users WHERE id=?", (uid,)).fetchone()
            if not user:
                raise HTTPException(401, "회원 정보가 없습니다.")
            return dict(user)

    def get_request(db, rid, user):
        row = db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        if not row:
            raise HTTPException(404,"신청을 찾을 수 없습니다.")
        if user["role"] != "admin" and row["user_id"] != user["id"]:
            raise HTTPException(403,"다른 사람의 신청에는 접근할 수 없습니다.")
        return row

    @app.get("/api/health")
    def health():
        return {"status":"ok"}

    @app.post("/api/register", status_code=201)
    def register(form: Credentials):
        try:
            stored = password_hash(form.password)
            with transaction(path) as db:
                db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'user')",(form.username,stored))
        except sqlite3.IntegrityError:
            raise HTTPException(409,"이미 사용 중인 아이디입니다.")
        return {"message":"회원가입 완료"}

    @app.post("/api/login")
    def login(form: Credentials):
        with transaction(path) as db:
            row = db.execute("SELECT * FROM users WHERE username=?", (form.username,)).fetchone()
        if not row or not password_ok(form.password,row["password_hash"]):
            raise HTTPException(401,"아이디 또는 비밀번호가 올바르지 않습니다.")
        now = int(time.time())
        token = jwt.encode({"sub":str(row["id"]),"iat":now,"exp":now+3600},secret,algorithm="HS256")
        return {"access_token":token,"user":{"id":row["id"],"username":row["username"],"role":row["role"]}}

    @app.get("/api/me")
    def me(user=Depends(current_user)):
        return user

    @app.get("/api/requests")
    def list_requests(user=Depends(current_user)):
        with transaction(path) as db:
            query = "SELECT r.*,u.username FROM requests r JOIN users u ON r.user_id=u.id"
            rows = db.execute(query+" ORDER BY r.id DESC") if user["role"]=="admin" else db.execute(query+" WHERE r.user_id=? ORDER BY r.id DESC",(user["id"],))
            return [dict(row) for row in rows]

    @app.get("/api/requests/{rid}")
    def detail(rid:int,user=Depends(current_user)):
        with transaction(path) as db:
            row = dict(get_request(db,rid,user))
            row["history"] = [dict(x) for x in db.execute(
                "SELECT h.*,u.username FROM history h JOIN users u ON h.actor_id=u.id WHERE request_id=? ORDER BY h.id",(rid,))]
            return row

    @app.post("/api/requests",status_code=201)
    def create(form: RequestForm,user=Depends(current_user)):
        if user["role"]!="user":
            raise HTTPException(403,"신청자 계정만 신청할 수 있습니다.")
        try:
            with transaction(path) as db:
                cur=db.execute("INSERT INTO requests(user_id,kind,title,description,price) VALUES(?,?,?,?,?)",
                    (user["id"],form.kind,form.title,form.description,PRICES[form.kind]))
                rid=cur.lastrowid
                audit(db,rid,user["id"],"create",None,"pending")
                return dict(db.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone())
        except sqlite3.IntegrityError as exc:
            if "requests.user_id, requests.kind" in str(exc):
                raise HTTPException(409,"같은 유형의 진행 중인 신청이 이미 있습니다.")
            raise HTTPException(500,"저장에 실패했습니다.")

    @app.put("/api/requests/{rid}")
    def update(rid:int,form:RequestForm,user=Depends(current_user)):
        if user["role"]!="user":
            raise HTTPException(403,"신청자만 신청 내용을 수정할 수 있습니다.")
        try:
            with transaction(path) as db:
                row=get_request(db,rid,user)
                if row["status"]!="pending":
                    raise HTTPException(409,"대기 중인 신청만 수정할 수 있습니다.")
                db.execute("UPDATE requests SET kind=?,title=?,description=?,price=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                  (form.kind,form.title,form.description,PRICES[form.kind],rid))
                audit(db,rid,user["id"],"edit","pending","pending")
                return dict(db.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone())
        except sqlite3.IntegrityError as exc:
            if "requests.user_id, requests.kind" in str(exc):
                raise HTTPException(409,"같은 유형의 진행 중인 신청이 이미 있습니다.")
            raise HTTPException(500,"저장에 실패했습니다.")

    @app.post("/api/requests/{rid}/transition")
    def transition(rid:int, form:Action, user=Depends(current_user)):
        expected,new = STATES[form.action]
        role = "user" if form.action=="cancel" else "admin"
        if user["role"]!=role:
            raise HTTPException(403,"이 작업을 수행할 권한이 없습니다.")
        # 상태 변경과 이력 기록을 동일 트랜잭션으로 처리한다.
        with transaction(path) as db:
            row=get_request(db,rid,user)
            if row["status"]!=expected:
                raise HTTPException(409,"현재 상태에서는 이 작업을 수행할 수 없습니다.")
            db.execute("UPDATE requests SET status=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(new,rid))
            audit(db,rid,user["id"],form.action,expected,new)
            return dict(db.execute("SELECT * FROM requests WHERE id=?",(rid,)).fetchone())

    @app.exception_handler(sqlite3.Error)
    async def db_error(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=500,content={"detail":"DB 처리에 실패했습니다. 변경사항은 저장되지 않았습니다."})

    app.mount("/",StaticFiles(directory=ROOT/"static",html=True),name="static")
    return app
