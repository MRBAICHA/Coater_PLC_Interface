"""
plc_to_postgres.py
------------------
อ่านค่า tag จาก PLC Allen-Bradley (ผ่าน pycomm3 / EtherNet-IP) แล้วเก็บลง PostgreSQL
รองรับหลาย Coater line พร้อมกัน (L1-L5) — แต่ละ line อ่าน/บันทึกในเธรดของตัวเอง
และมีคอลัมน์ line_name / line_ip กำกับไว้ในตาราง เพื่อแยกข้อมูลแต่ละ line ตอน query ย้อนหลัง

ติดตั้ง dependency ก่อนใช้งาน:
    pip install pycomm3 psycopg2-binary

โครงสร้างตาราง: ใช้แบบ EAV (tag, value, timestamp) เพราะ tag มีหลายชนิดข้อมูล
(bool, int, float, string) ปนกัน — ยืดหยุ่นกว่าตารางแบบ column ตายตัว
และเพิ่ม/ลบ tag ทีหลังได้โดยไม่ต้อง ALTER TABLE
"""

import argparse
import time
import logging
import threading
from datetime import datetime, timezone

from pycomm3 import LogixDriver
import psycopg2
from psycopg2.extras import execute_values

from db_config import PG_CONFIG, require_password

# ============================================================
# CONFIG — แก้ตรงนี้ให้ตรงกับ environment จริง
# ============================================================

# Coater line ทั้งหมดที่รู้จัก — key คือชื่อ line ที่ใช้อ้างอิงตอนรัน (--lines L1,L3)
LINES = {
    "L1": "10.232.145.11",
    "L2": "10.232.145.12",
    "L3": "10.232.145.13",
    "L4": "10.232.145.14",
    "L5": "10.232.145.15",
}

POLL_INTERVAL_SEC = 10.0  # เก็บทุก 10 วินาที

TABLE_NAME = "plc_readings"

# tag list ตามที่ให้มา (ตัดเครื่องหมาย ' ท้ายชื่อออกแล้ว — เช็คกับทีม PLC
# อีกครั้งว่าชื่อจริงตรงกันไหม ตัวพิมพ์เล็ก/ใหญ่มีผล)
# สมมติว่าทุก line มีโครงสร้าง tag เหมือนกัน (ระบบเดียวกัน ต่างแค่ตัวเครื่อง)
TAGS = [
    "RecipeNameMainActual",
    "Recipe_main_system_actual[0]",
    "Recipe_main_system_actual[1]",
    "Recipe_main_system_actual[2]",
    "Recipe_main_system_actual[3]",
    "Recipe_main_system_actual[4]",
    "Recipe_main_system_actual[5]",
    "Recipe_system_1100_actual_kg[7]",
    "Recipe_system_1100_actual_percentage[7]",
    "Recipe_system_1200_actual_kg[8]",
    "Recipe_system_1200_actual_percentage[8]",
    "Recipe_system_400_actual_kg[9]",
    "Recipe_system_400_actual_percentage[9]",
    "HMI_tags_system_coater.Setpoint_pellets",
    "Status_HMI_system_coater.Weight_WT001",
    "HMI_tags_system_coater.Actual_dosed_pellets",
    "HMI_tags_system_1100.Setpoint[1]",
    "HMI_tags_system_1100.Actual_dosed[1]",
    "HMI_tags_system_1200.Setpoint[1]",
    "HMI_tags_system_1200.Actual_dosed[1]",
    "HMI_tags_system_400.Setpoint[1]",
    "Status_HMI_system_400.Weight_WT400",
    "HMI_tags_system_400.Actual_dosed[1]",
    "FT1130:I1.Process_variables_Mass_Flow",
    "FT1130:I1.Process_variables_Totalizer1",
    "FT1130:I1.Process_variables_Temperature",
    "FT1230:I1.Process_variables_Mass_Flow",
    "FT1230:I1.Process_variables_Totalizer1",
    "FT1230:I1.Process_variables_Temperature",
    "Status_HMI_system_coater.Pressure_PT1150",
    "Status_HMI_system_1100.Motor_data_EM1x30.Actual_frequency",
    "Status_HMI_system_1200.Motor_data_EM1x30.Actual_frequency",
    "HMI_tags_system_coater.Sequence_recipe_handling",
    "HMI_tags_system_coater.BatchCounter",
    "HMI_tags_system_coater.Inflight_pellets",
    "Settings_system_1100.REAL24[1]",
    "Settings_system_1100.REAL20[1]",
    "Settings_system_1200.REAL24[1]",
    "Settings_system_1200.REAL20[1]",
    "HMI_tags_system_1100.Show_accept_dosing_error",
    "HMI_tags_system_1100.Dosing_error_acknowledge",
    "HMI_tags_system_1200.Show_accept_dosing_error",
    "HMI_tags_system_1200.Dosing_error_acknowledge",
    # มอเตอร์เดิน/หยุดจริง (2026-11-27, user: "ตรวจสอบกับ PLC Coater ด้วยว่ามี tag การ run motor ไหม")
    # EM001 = มอเตอร์หลักของ coater (อินเวอร์เตอร์ EM001:I) — ใช้ตัดสินสถานะเดิน/หยุดใน MES
    # (Production_running ใช้ไม่ได้ — L2 ค้าง True ทั้งที่มอเตอร์หยุด)
    "Coater_actuators.EM001.Motor_is_running",
    "EM001:I.OutputFrequency",
    "EM001:I.OutputCurrent",
    "Coater_actuators.EM020.Motor_is_running",
    "Coater_actuators.EM021.Motor_is_running",
    "Coater_actuators.EM023.Motor_is_running",
    "Coater_actuators.EM027.Motor_is_running",
    "Communication_recipe_control_program.Production_running",
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logging.getLogger("pycomm3").setLevel(logging.WARNING)  # ตัด debug log ของ pycomm3 ที่ถี่มาก (ทุก packet)
log = logging.getLogger("plc_to_postgres")


def parse_args():
    p = argparse.ArgumentParser(description="อ่าน tag จาก PLC Allen-Bradley หลาย line แล้วเก็บลง PostgreSQL")
    p.add_argument(
        "--lines", default="all",
        help=(
            "ระบุ line ที่จะอ่าน คั่นด้วย comma เช่น L1,L3 หรือ IP ตรง ๆ เช่น 10.232.145.11 "
            f"(default: all = ทุก line ที่รู้จัก: {', '.join(LINES)})"
        ),
    )
    p.add_argument("--interval", type=float, default=POLL_INTERVAL_SEC,
                    help=f"วินาทีต่อรอบการอ่าน/บันทึกของแต่ละ line (default: {POLL_INTERVAL_SEC})")
    return p.parse_args()


def resolve_lines(spec):
    """แปลง --lines เป็น dict {line_name: ip} — รับได้ทั้งชื่อ line (L1..L5) และ IP ตรง ๆ"""
    if spec.strip().lower() == "all":
        return dict(LINES)

    ip_to_name = {ip: name for name, ip in LINES.items()}
    result = {}
    for token in spec.split(","):
        token = token.strip()
        if not token:
            continue
        if token in LINES:
            result[token] = LINES[token]
        elif token in ip_to_name:
            result[ip_to_name[token]] = token
        else:
            # IP ที่ไม่รู้จักล่วงหน้า (line ใหม่/ยังไม่ได้ตั้งชื่อ) ใช้ IP เป็นชื่อไปเลย
            result[token] = token
    return result


# ============================================================
# DATABASE HELPERS
# ============================================================

def get_pg_connection():
    return psycopg2.connect(**PG_CONFIG)


def ensure_table(conn):
    """สร้างตารางถ้ายังไม่มี — รันครั้งแรกครั้งเดียวพอ"""
    with conn.cursor() as cur:
        cur.execute(f"""
            CREATE TABLE IF NOT EXISTS {TABLE_NAME} (
                id          BIGSERIAL PRIMARY KEY,
                ts          TIMESTAMPTZ NOT NULL,
                line_name   TEXT NOT NULL,
                line_ip     TEXT NOT NULL,
                tag_name    TEXT NOT NULL,
                value_text  TEXT,
                value_num   DOUBLE PRECISION
            );
        """)
        # index สำหรับ query ตาม line + tag + ช่วงเวลา (ใช้บ่อยตอนทำ trend/report)
        cur.execute(f"""
            CREATE INDEX IF NOT EXISTS idx_{TABLE_NAME}_line_tag_ts
            ON {TABLE_NAME} (line_name, tag_name, ts DESC);
        """)
    conn.commit()
    log.info("ตรวจสอบ/สร้างตาราง %s เรียบร้อย", TABLE_NAME)


def insert_readings(conn, rows):
    """
    rows: list ของ tuple (timestamp, line_name, line_ip, tag_name, value_text, value_num)
    ใช้ execute_values เพื่อ insert ทีเดียวหลายแถว เร็วกว่า insert ทีละแถวมาก
    """
    if not rows:
        return
    with conn.cursor() as cur:
        execute_values(
            cur,
            f"INSERT INTO {TABLE_NAME} (ts, line_name, line_ip, tag_name, value_text, value_num) VALUES %s",
            rows,
        )
    conn.commit()


# ============================================================
# PLC READ HELPERS
# ============================================================

def read_all_tags(plc, tags):
    """
    อ่าน tag ทั้งหมดในคำสั่งเดียว (batch read) เพื่อลด round-trip
    คืนค่าเป็น list of pycomm3 result object
    """
    return plc.read(*tags)


def to_rows(results, ts, line_name, line_ip):
    """แปลงผลลัพธ์จาก pycomm3 เป็น rows พร้อม insert ลง postgres"""
    rows = []
    for r in results:
        if r.error:
            log.warning("[%s] อ่าน tag ไม่ได้: %s -> %s", line_name, r.tag, r.error)
            continue

        value = r.value
        value_num = None
        # STRING tag ของ Logix เป็น fixed-length เติม NUL (\x00) ท้ายค่าที่ใช้จริงเสมอ
        # และ Postgres text ไม่ยอมรับ NUL ในตัวอักษรเลย (error: string literal cannot
        # contain NUL) ต้องตัดออกก่อน insert ทุกครั้ง
        value_text = str(value).replace("\x00", "")

        # ถ้าเป็นตัวเลข (int/float/bool) เก็บลง value_num ด้วย
        # เพื่อให้ query/plot กราฟได้ง่ายขึ้น
        if isinstance(value, bool):
            value_num = 1.0 if value else 0.0
        elif isinstance(value, (int, float)):
            value_num = float(value)

        rows.append((ts, line_name, line_ip, r.tag, value_text, value_num))
    return rows


# ============================================================
# PAUSE / RESUME CONTROL (กำกับทุก line พร้อมกัน)
# ============================================================
# ควบคุมผ่านการพิมพ์คำสั่งใน console ระหว่างสคริปต์กำลังรัน:
#   p + Enter  -> pause การอ่านทุก line (หยุดพักชั่วคราว ไม่ยกเลิกการเชื่อมต่อ)
#   r + Enter  -> resume กลับมาอ่านต่อ
#   q + Enter  -> หยุดโปรแกรมทั้งหมด
#   (Ctrl+C ก็หยุดโปรแกรมได้เหมือนกัน)

class PauseController:
    def __init__(self):
        self.paused = threading.Event()
        self.stopped = threading.Event()
        self._thread = threading.Thread(target=self._listen, daemon=True)

    def start(self):
        self._thread.start()

    def _listen(self):
        while not self.stopped.is_set():
            try:
                cmd = input().strip().lower()
            except EOFError:
                break
            if cmd == "p":
                self.paused.set()
                log.info(">>> PAUSED (ทุก line) — พิมพ์ 'r' แล้ว Enter เพื่ออ่านต่อ")
            elif cmd == "r":
                self.paused.clear()
                log.info(">>> RESUMED — เริ่มอ่านต่อทุก line")
            elif cmd == "q":
                self.stopped.set()
                log.info(">>> กำลังหยุดโปรแกรมทั้งหมด ...")
            elif cmd:
                log.info("คำสั่งไม่รู้จัก: '%s' (ใช้ p / r / q)", cmd)

    def is_paused(self):
        return self.paused.is_set()

    def is_stopped(self):
        return self.stopped.is_set()


# ============================================================
# WORKER — อ่าน + บันทึก 1 line ต่อ 1 เธรด (แต่ละ line มี PG connection เป็นของตัวเอง)
# ============================================================

OK_LOG_EVERY_SEC = 300


def line_worker(line_name, line_ip, poll_interval, controller: PauseController):
    log.info("[%s] เชื่อมต่อ PLC ที่ %s ...", line_name, line_ip)
    pg_conn = get_pg_connection()
    last_ok_log = 0.0
    try:
        while not controller.is_stopped():
            try:
                with LogixDriver(line_ip) as plc:
                    if not plc.connected:
                        log.error("[%s] เชื่อมต่อ PLC ไม่สำเร็จ ตรวจสอบ IP/network — ลองใหม่ใน 5 วินาที", line_name)
                        time.sleep(5)
                        continue

                    log.info("[%s] เชื่อมต่อ PLC สำเร็จ: %s", line_name, plc.info.get("product_name", "unknown"))

                    # นับ error ติดกัน — พบจริง 2026-08-26 ว่า Line 3 ค้าง error "failed to
                    # send message" ทุก 10 วิ นานถึง 15 ชม. โดยไม่มีวันหลุดออกจาก loop นี้เอง
                    # เพราะ except ด้านล่าง (เดิม) กลืน exception ทุกชนิดแล้ววนอ่านต่อด้วย
                    # `plc` connection object ตัวเดิมที่พังไปแล้วซ้ำๆ ไม่เคยลอง reconnect ใหม่เลย
                    # (การ reconnect จริงอยู่ที่ `with LogixDriver(...)` ของ outer loop ซึ่งไม่เคย
                    # ถูกเรียกซ้ำเพราะ exception ไม่เคยหลุดออกไปถึงมัน) — แก้โดยนับ error ติดกัน
                    # แล้ว break ออกจาก inner loop เมื่อเกิน threshold เพื่อบังคับให้ `with` block
                    # ปิด connection เดิมทิ้งและ reconnect ใหม่จริง ๆ ผ่าน outer loop
                    consecutive_failures = 0
                    max_consecutive_failures = 3  # ~30 วิที่ poll ทุก 10 วิ ก่อนยอมทิ้ง connection

                    while not controller.is_stopped():
                        loop_start = time.time()

                        if controller.is_paused():
                            # ระหว่าง pause ไม่อ่าน PLC และไม่ insert ลง DB เลย
                            time.sleep(0.5)
                            continue

                        ts = datetime.now(timezone.utc)
                        try:
                            results = read_all_tags(plc, TAGS)
                            rows = to_rows(results, ts, line_name, line_ip)
                            insert_readings(pg_conn, rows)
                            # log สำเร็จแค่ทุก 5 นาที/line — เดิม log ทุกรอบ (ทุก ~2-10 วิ × 5 line) ทำให้
                            # pm2-service-out.log โตถึง 1.25 GB (2026-11-27)
                            if time.time() - last_ok_log >= OK_LOG_EVERY_SEC:
                                log.info("[%s] บันทึกข้อมูลสำเร็จ %d tag", line_name, len(rows))
                                last_ok_log = time.time()
                            consecutive_failures = 0
                        except Exception as e:
                            consecutive_failures += 1
                            # ไม่ให้ error ครั้งเดียวทำให้ loop ตายทั้งหมด — แต่ถ้าติดกันหลายครั้ง
                            # แปลว่า connection เดิมพังจริง ไม่ใช่ error ชั่วคราวจุดเดียว
                            log.error("[%s] เกิดข้อผิดพลาดระหว่าง read/insert (%d/%d ติดกัน): %s",
                                      line_name, consecutive_failures, max_consecutive_failures, e)
                            try:
                                pg_conn.rollback()
                            except Exception:
                                # rollback() เองก็พัง แปลว่า pg_conn ตายจริง (เช่น Postgres ปิด
                                # connection ทิ้งตอนดิสก์เต็ม 2026-08-28 09:29) — เดิม code จุดนี้
                                # ไม่เคยเปิด connection ใหม่เลย มีแต่ logic reconnect ฝั่ง PLC
                                # เท่านั้น ทำให้ทุก insert หลังจากนี้พังตลอดไปแม้ PLC จะเชื่อมต่อ
                                # สำเร็จก็ตาม จนกว่าจะมีคน restart process เอง (เกิดขึ้นจริงกับ
                                # coater-plc-logger วันนั้น) — เปิด connection ใหม่ทดแทนตรงนี้แทน
                                log.error("[%s] PostgreSQL connection ใช้งานไม่ได้แล้ว — เปิด connection ใหม่", line_name)
                                try:
                                    pg_conn.close()
                                except Exception:
                                    pass
                                pg_conn = get_pg_connection()
                            if consecutive_failures >= max_consecutive_failures:
                                log.error("[%s] ล้มเหลวติดกัน %d ครั้ง — ทิ้ง connection เดิมแล้วเชื่อมต่อใหม่",
                                          line_name, consecutive_failures)
                                time.sleep(2)  # กันไม่ให้ยิง reconnect รัวเกินไปถ้าปลายทางดับจริง
                                break  # หลุดออกจาก `with LogixDriver` -> outer loop เปิด connection ใหม่

                        elapsed = time.time() - loop_start
                        time.sleep(max(0, poll_interval - elapsed))
            except Exception as e:
                log.error("[%s] หลุดจาก PLC หรือเชื่อมต่อไม่ได้: %s — ลองใหม่ใน 5 วินาที", line_name, e)
                time.sleep(5)
    finally:
        pg_conn.close()
        log.info("[%s] ปิดการเชื่อมต่อ PostgreSQL แล้ว", line_name)


def main():
    require_password()
    args = parse_args()
    poll_interval = args.interval
    lines = resolve_lines(args.lines)

    if not lines:
        log.error("ไม่พบ line ให้อ่าน — เช็คค่า --lines")
        return

    log.info("เชื่อมต่อ PostgreSQL เพื่อเตรียมตาราง ...")
    setup_conn = get_pg_connection()
    ensure_table(setup_conn)
    setup_conn.close()

    log.info("จะอ่านทั้งหมด %d line: %s", len(lines),
              ", ".join(f"{name}={ip}" for name, ip in lines.items()))
    log.info("พิมพ์ 'p' + Enter เพื่อ pause ทุก line, 'r' + Enter เพื่อ resume, 'q' + Enter เพื่อหยุดทั้งหมด")

    controller = PauseController()
    controller.start()

    threads = [
        threading.Thread(target=line_worker, args=(name, ip, poll_interval, controller), daemon=True)
        for name, ip in lines.items()
    ]
    for t in threads:
        t.start()

    try:
        while not controller.is_stopped():
            time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("หยุดการทำงานตามคำสั่งผู้ใช้ (Ctrl+C)")
        controller.stopped.set()

    for t in threads:
        t.join(timeout=poll_interval + 5)


if __name__ == "__main__":
    main()
