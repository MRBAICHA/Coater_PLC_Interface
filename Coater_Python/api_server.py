"""
api_server.py
--------------
FastAPI endpoint เล็กๆ สำหรับดึงค่าล่าสุดจากตาราง plc_readings (PostgreSQL)
มาให้หน้า dashboard (coater_dashboard.html) เรียกใช้แทน mock data

ติดตั้งก่อนใช้งาน:
    pip install fastapi uvicorn psycopg2-binary

รัน:
    uvicorn api_server:app --host 0.0.0.0 --port 8000

จากนั้นแก้ coater_dashboard.html ให้ fetch('http://<server-ip>:8000/latest')
แทนฟังก์ชัน mock (ดูจุดที่ระบุไว้ด้านล่างของไฟล์นี้)
"""

from datetime import datetime

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import psycopg2
import psycopg2.extras

from db_config import PG_CONFIG, require_password

# กันดึงข้อมูลย้อนหลังทีเดียวเยอะเกินไปจนค้าง (เช่น เผลอเลือกช่วงเวลาเป็นปี)
MAX_HISTORY_ROWS = 20000

TABLE_NAME = "plc_readings"

require_password()  # เช็คตั้งแต่ตอน import — ถ้าลืมตั้ง COATER_PG_PASSWORD จะ error ทันทีตอน start ไม่ใช่ตอนมี request แรกเข้ามา

app = FastAPI(title="Coater PLC Data API")

# เปิด CORS ให้หน้า dashboard (ซึ่งอาจรันจากคนละ origin/ไฟล์) เรียก API นี้ได้
# ถ้าจะใช้งานจริงในโรงงาน แนะนำจำกัด allow_origins ให้เจาะจงแทน "*"
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


def get_conn():
    return psycopg2.connect(**PG_CONFIG)


@app.get("/lines")
def lines():
    """คืนรายชื่อ line ทั้งหมดที่เคยมีข้อมูลในตาราง พร้อม IP — ใช้ทำ dropdown เลือก line"""
    try:
        conn = get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(f"""
                SELECT DISTINCT line_name, line_ip
                FROM {TABLE_NAME}
                ORDER BY line_name;
            """)
            rows = cur.fetchall()
        conn.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")

    return [{"line_name": r["line_name"], "line_ip": r["line_ip"]} for r in rows]


@app.get("/tags")
def tags(line: str | None = None):
    """รายชื่อ tag ทั้งหมดที่เคยบันทึกไว้ (ของ line ที่ระบุ ถ้าไม่ระบุจะรวมทุก line) — ใช้ทำ dropdown เลือก tag ตอนดูย้อนหลัง"""
    try:
        conn = get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if line:
                cur.execute(f"""
                    SELECT DISTINCT tag_name FROM {TABLE_NAME}
                    WHERE line_name = %s
                    ORDER BY tag_name;
                """, (line,))
            else:
                cur.execute(f"""
                    SELECT DISTINCT tag_name FROM {TABLE_NAME}
                    ORDER BY tag_name;
                """)
            rows = cur.fetchall()
        conn.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")

    return [r["tag_name"] for r in rows]


@app.get("/latest")
def latest(line: str | None = None):
    """
    คืนค่าล่าสุดของทุก tag ของ line ที่ระบุ (หรือทุก line ถ้าไม่ระบุ) ในรูปแบบ:
    {
        "tag_name": {"ts": "...", "value_num": 123.4, "value_text": "123.4"},
        ...
    }
    ตัวอย่างเรียก: /latest?line=L3
    """
    try:
        conn = get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if line:
                cur.execute(f"""
                    SELECT DISTINCT ON (tag_name)
                        tag_name, ts, value_num, value_text
                    FROM {TABLE_NAME}
                    WHERE line_name = %s
                    ORDER BY tag_name, ts DESC;
                """, (line,))
            else:
                cur.execute(f"""
                    SELECT DISTINCT ON (tag_name)
                        tag_name, ts, value_num, value_text
                    FROM {TABLE_NAME}
                    ORDER BY tag_name, ts DESC;
                """)
            rows = cur.fetchall()
        conn.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")

    result = {}
    for row in rows:
        result[row["tag_name"]] = {
            "ts": row["ts"].isoformat() if row["ts"] else None,
            "value_num": row["value_num"],
            "value_text": row["value_text"],
        }
    return result


@app.get("/history")
def history(
    tag: str,
    line: str | None = None,
    limit: int = 60,
    start: datetime | None = None,
    end: datetime | None = None,
):
    """
    คืนค่าย้อนหลังของ tag เดียว (ของ line ที่ระบุ ถ้าไม่ระบุจะรวมทุก line) สำหรับวาดกราฟ trend

    โหมดปกติ (ไม่ระบุ start/end): เอาแถวล่าสุด `limit` แถว
    โหมดเลือกช่วงเวลา (ระบุ start และ/หรือ end แบบ ISO8601 เช่น 2026-08-03T00:00:00):
        เอาทุกแถวในช่วงนั้น เรียงเก่า -> ใหม่ (จำกัดไม่เกิน MAX_HISTORY_ROWS แถวกันค้าง)

    ตัวอย่างเรียก:
        /history?tag=FT1130:I1.Process_variables_Mass_Flow&line=L3&limit=60
        /history?tag=FT1130:I1.Process_variables_Mass_Flow&line=L3&start=2026-08-03T08:00:00&end=2026-08-03T12:00:00
    """
    use_range = start is not None or end is not None

    try:
        conn = get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            if use_range:
                conditions = ["tag_name = %s"]
                params = [tag]
                if line:
                    conditions.append("line_name = %s")
                    params.append(line)
                if start:
                    conditions.append("ts >= %s")
                    params.append(start)
                if end:
                    conditions.append("ts <= %s")
                    params.append(end)
                params.append(MAX_HISTORY_ROWS)
                cur.execute(f"""
                    SELECT ts, value_num, value_text
                    FROM {TABLE_NAME}
                    WHERE {' AND '.join(conditions)}
                    ORDER BY ts ASC
                    LIMIT %s;
                """, params)
                rows = cur.fetchall()
            else:
                if line:
                    cur.execute(f"""
                        SELECT ts, value_num, value_text
                        FROM {TABLE_NAME}
                        WHERE tag_name = %s AND line_name = %s
                        ORDER BY ts DESC
                        LIMIT %s;
                    """, (tag, line, limit))
                else:
                    cur.execute(f"""
                        SELECT ts, value_num, value_text
                        FROM {TABLE_NAME}
                        WHERE tag_name = %s
                        ORDER BY ts DESC
                        LIMIT %s;
                    """, (tag, limit))
                rows = cur.fetchall()
                rows.reverse()  # โหมด limit ล่าสุด เรียงใหม่ -> เก่าตอน query แล้วพลิกกลับให้เก่า -> ใหม่ สำหรับกราฟ
        conn.close()
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database error: {e}")

    return [
        {"ts": r["ts"].isoformat(), "value_num": r["value_num"], "value_text": r["value_text"]}
        for r in rows
    ]


@app.get("/health")
def health():
    """เช็คว่า API + DB ยังเชื่อมต่อได้ปกติ"""
    try:
        conn = get_conn()
        conn.close()
        return {"status": "ok"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Database unreachable: {e}")
