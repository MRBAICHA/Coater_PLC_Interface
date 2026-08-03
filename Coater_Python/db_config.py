"""
db_config.py
------------
ตั้งค่าการเชื่อมต่อ PostgreSQL ให้ plc_to_postgres.py และ api_server.py ใช้ร่วมกัน
อ่านค่าจาก environment variable แทนการฝัง password ตรงในโค้ด — ไฟล์นี้จะถูก push ขึ้น git
ด้วย ห้ามใส่ password จริงลงในไฟล์นี้เด็ดขาด

วิธีตั้งค่าก่อนรันจริงบนเครื่อง (Windows PowerShell):
    $env:COATER_PG_PASSWORD = "รหัสผ่านจริงของ coater_user"
    python plc_to_postgres.py

หรือจะตั้งถาวรระดับเครื่อง (ต้องเปิด PowerShell ใหม่ถึงจะเห็นผล):
    setx COATER_PG_PASSWORD "รหัสผ่านจริงของ coater_user"

ตัวแปรอื่นที่ปรับได้ (ถ้า DB ไม่ได้อยู่บนเครื่องเดียวกัน หรือใช้ชื่อ database/user อื่น):
    COATER_PG_HOST, COATER_PG_PORT, COATER_PG_DBNAME, COATER_PG_USER
"""

import os

PG_CONFIG = {
    "host": os.environ.get("COATER_PG_HOST", "localhost"),
    "port": int(os.environ.get("COATER_PG_PORT", "5432")),
    "dbname": os.environ.get("COATER_PG_DBNAME", "coater_data"),
    "user": os.environ.get("COATER_PG_USER", "coater_user"),
    "password": os.environ.get("COATER_PG_PASSWORD", ""),
}


def require_password():
    """เรียกก่อนเชื่อมต่อจริง — เตือนชัดเจนถ้าลืมตั้ง COATER_PG_PASSWORD แทนที่จะปล่อยให้ psycopg2 error มั่ว ๆ"""
    if not PG_CONFIG["password"]:
        raise RuntimeError(
            "ยังไม่ได้ตั้งค่า COATER_PG_PASSWORD — ตั้งก่อนรัน เช่น:\n"
            '  $env:COATER_PG_PASSWORD = "รหัสผ่านจริงของ coater_user"\n'
            "ดูรายละเอียดใน db_config.py / README.md"
        )
