import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from app import create_app, transaction, password_hash

class CommissionTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.db=Path(self.temp.name)/"test.db"
        self.client=TestClient(create_app(self.db,"test-secret-only-"+"a"*40))
        with transaction(self.db) as db:
            db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,'admin')",("admin",password_hash("testing123")))
        self.user=self.account("alice")
        self.other=self.account("bobby")
        self.admin=self.login("admin")
        self.form={"kind":"poster","title":"Character poster","description":"Red and gold"}
    def tearDown(self):
        self.client.close()
        self.temp.cleanup()
    def account(self,username):
        self.assertEqual(self.client.post("/api/register",json={"username":username,"password":"testing123"}).status_code,201)
        return self.login(username)
    def login(self,username):
        result=self.client.post("/api/login",json={"username":username,"password":"testing123"})
        self.assertEqual(result.status_code,200)
        return {"Authorization":"Bearer "+result.json()["access_token"]}
    def create(self):
        result=self.client.post("/api/requests",json=self.form,headers=self.user)
        self.assertEqual(result.status_code,201)
        return result.json()["id"]
    def change(self,id,action,headers):
        return self.client.post(f"/api/requests/{id}/transition",json={"action":action},headers=headers)
    def detail(self,id):
        return self.client.get(f"/api/requests/{id}",headers=self.user).json()
    def test_01_normal_flow_and_persistence(self):
        id=self.create()
        self.assertEqual(self.client.put(f"/api/requests/{id}",json={**self.form,"title":"Edited"},headers=self.user).status_code,200)
        self.assertEqual(self.change(id,"accept",self.admin).status_code,200)
        self.assertEqual(self.change(id,"complete",self.admin).status_code,200)
        row=self.detail(id)
        self.assertEqual((row["status"],row["title"],row["price"]),("completed","Edited",7000))
        self.assertEqual([h["action"] for h in row["history"]],["create","edit","accept","complete"])
        # 새로운 앱 인스턴스가 같은 DB에 저장된 값을 읽어야 한다.
        with TestClient(create_app(self.db,"test-secret-only-"+"a"*40)) as fresh:
            self.assertEqual(fresh.get(f"/api/requests/{id}",headers=self.user).json()["status"],"completed")
    def test_02_auth_and_ownership(self):
        id=self.create()
        self.assertEqual(self.client.get("/api/requests").status_code,401)
        self.assertEqual(self.client.get("/api/requests",headers=self.other).json(),[])
        self.assertEqual(self.client.get(f"/api/requests/{id}",headers=self.other).status_code,403)
        self.assertEqual(self.client.put(f"/api/requests/{id}",json=self.form,headers=self.other).status_code,403)
        self.assertEqual(self.change(id,"cancel",self.other).status_code,403)
        self.assertEqual(self.change(id,"accept",self.user).status_code,403)
        self.assertEqual(self.detail(id)["status"],"pending")
    def test_03_duplicate_and_input(self):
        id=self.create()
        self.assertEqual(self.client.post("/api/requests",json=self.form,headers=self.user).status_code,409)
        self.assertEqual(self.client.post("/api/requests",json={**self.form,"title":"   "},headers=self.user).status_code,422)
        self.assertEqual(len(self.client.get("/api/requests",headers=self.user).json()),1)
        self.assertEqual(len(self.detail(id)["history"]),1)
    def test_04_cancel_and_invalid_states(self):
        id=self.create()
        self.assertEqual(self.change(id,"cancel",self.user).status_code,200)
        self.assertEqual(self.change(id,"accept",self.admin).status_code,409)
        self.assertEqual(self.change(id,"cancel",self.user).status_code,409)
        self.assertEqual(self.client.put(f"/api/requests/{id}",json=self.form,headers=self.user).status_code,409)
        self.assertEqual(self.detail(id)["status"],"cancelled")
        self.assertEqual(len(self.detail(id)["history"]),2)
        self.create() # 종료된 유형은 다시 신청 가능
    def test_05_reject_and_accept_restriction(self):
        id=self.create()
        self.assertEqual(self.change(id,"reject",self.admin).status_code,200)
        self.assertEqual(self.change(id,"accept",self.admin).status_code,409)
        id=self.create()
        self.assertEqual(self.change(id,"complete",self.admin).status_code,409)
        self.assertEqual(self.change(id,"accept",self.admin).status_code,200)
        self.assertEqual(self.change(id,"accept",self.admin).status_code,409)
        self.assertEqual(self.change(id,"cancel",self.user).status_code,409)
        self.assertEqual(self.client.put(f"/api/requests/{id}",json=self.form,headers=self.user).status_code,409)
        self.assertEqual(self.detail(id)["status"],"accepted")
    def test_06_transaction_rollback(self):
        id=self.create()
        with transaction(self.db) as db:
            db.execute("""CREATE TRIGGER fail_history BEFORE INSERT ON history
                WHEN NEW.action='accept' BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
        self.assertEqual(self.change(id,"accept",self.admin).status_code,500)
        row=self.detail(id)
        self.assertEqual(row["status"],"pending")
        self.assertEqual(len(row["history"]),1)
    def test_07_password_hash_and_role(self):
        with transaction(self.db) as db:
            row=db.execute("SELECT * FROM users WHERE username='alice'").fetchone()
            self.assertNotEqual(row["password_hash"],"testing123")
            self.assertEqual(row["role"],"user")
        self.assertEqual(self.client.post("/api/register",json={"username":"alice","password":"testing123"}).status_code,409)
        self.assertEqual(self.client.post("/api/login",json={"username":"alice","password":"badpass123"}).status_code,401)
        self.assertEqual(self.client.post("/api/register",json={"username":"eve","password":"testing123","role":"admin"}).status_code,201)
        self.assertEqual(self.client.get("/api/me",headers=self.login("eve")).json()["role"],"user")
    def test_08_duplicate_edit_and_admin_edit(self):
        id=self.create()
        other=self.client.post("/api/requests",json={**self.form,"kind":"pixel"},headers=self.user).json()["id"]
        self.assertEqual(self.client.put(f"/api/requests/{other}",json=self.form,headers=self.user).status_code,409)
        self.assertEqual(self.client.put(f"/api/requests/{id}",json=self.form,headers=self.admin).status_code,403)
        self.assertEqual(self.detail(other)["kind"],"pixel")

if __name__=="__main__":
    unittest.main()
