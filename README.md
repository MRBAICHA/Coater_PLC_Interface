# Coater PLC Data Logger

อ่านค่า tag จาก PLC Allen-Bradley (Coater Line 1-5 ผ่าน pycomm3 / EtherNet-IP) แล้วเก็บ log ลง
PostgreSQL พร้อม dashboard ดูค่าสด/ย้อนหลัง

## โครงสร้างไฟล์ (`Coater_Python/`)

| ไฟล์ | หน้าที่ |
|---|---|
| `plc_to_postgres.py` | ตัวเก็บ log หลัก — อ่าน tag จากทุก line แล้วเขียนลง PostgreSQL ต่อเนื่อง |
| `api_server.py` | FastAPI อ่านจาก PostgreSQL ให้ dashboard เรียกดูค่าสด/ย้อนหลัง |
| `coater_dashboard.html` | หน้าเว็บแสดงผล — เปิดตรงจากไฟล์ได้เลย ไม่ต้องมี web server |
| `db_config.py` | ตั้งค่าการเชื่อมต่อ PostgreSQL ร่วมกัน (อ่านจาก environment variable) |
| `test_read_plc.py` | สคริปต์ทดสอบอ่าน PLC ครั้งเดียว (read-only) ใช้เช็คก่อนรันจริง |
| `monitor_realtime.py` | ดูค่าสดบน console แบบ loop (read-only, ไม่ผ่าน DB) |
| `live_api_server.py` | เวอร์ชันสำรองไว้ดูค่าสดโดยไม่ต้องมี DB (ใช้ตอน setup PostgreSQL ยังไม่เสร็จ) |

## ติดตั้งบนเครื่องใหม่ (production machine)

### 1) ติดตั้ง Python และ PostgreSQL

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id PostgreSQL.PostgreSQL.16
```

### 2) Pull โค้ดแล้วติดตั้ง dependency

```powershell
git clone <URL ของ repo นี้>
cd Coater_Python
python -m pip install -r requirements.txt
```

### 3) สร้าง database + user บน PostgreSQL

```powershell
$psql = "C:\Program Files\PostgreSQL\16\bin\psql.exe"
& $psql -U postgres -h localhost -c "CREATE DATABASE coater_data;"
& $psql -U postgres -h localhost -c "CREATE USER coater_user WITH PASSWORD 'ตั้งรหัสผ่านเอง';"
& $psql -U postgres -h localhost -c "GRANT ALL PRIVILEGES ON DATABASE coater_data TO coater_user;"
& $psql -U postgres -h localhost -d coater_data -c "GRANT ALL ON SCHEMA public TO coater_user;"
```

### 4) ตั้งค่า password ผ่าน environment variable (ห้ามแก้ใส่ในโค้ดตรง ๆ)

```powershell
$env:COATER_PG_PASSWORD = "รหัสผ่านที่ตั้งไว้ข้อ 3"
```

ตัวแปรอื่นที่ปรับได้ถ้า DB ไม่ได้อยู่เครื่องเดียวกัน หรือใช้ชื่อ database/user อื่น: `COATER_PG_HOST`,
`COATER_PG_PORT`, `COATER_PG_DBNAME`, `COATER_PG_USER` — ดูรายละเอียดใน `db_config.py`

### 5) ตรวจสอบ IP ของแต่ละ Coater line

แก้ dict `LINES` ใน `plc_to_postgres.py` และ `KNOWN_LINES` ใน `live_api_server.py` ให้ตรงกับ IP จริง
ของแต่ละ line บนเครื่องนั้น (ค่าเริ่มต้นตอนนี้คือ L1=10.232.145.11 ... L5=10.232.145.15)

### 6) รัน

```powershell
# terminal 1 — เก็บ log ทุก line ต่อเนื่อง
python plc_to_postgres.py

# terminal 2 — API ให้ dashboard เรียก
python -m uvicorn api_server:app --host 0.0.0.0 --port 8000
```

เปิด `coater_dashboard.html` ในเบราว์เซอร์ (double-click ได้เลย ไม่ต้องมี web server)

## หมายเหตุสำหรับ production จริง

ตอนนี้ `plc_to_postgres.py` / `api_server.py` รันเป็น process ธรรมดา — ปิด terminal หรือ restart
เครื่องแล้วจะหยุดทำงาน ไม่ auto-restart เอง ถ้าจะใช้งานจริงต่อเนื่อง 24/7 แนะนำตั้งเป็น Windows
Service (เช่นผ่าน NSSM) แยกต่างหากอีกขั้นหนึ่ง
