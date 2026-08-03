"""
live_api_server.py
--------------------
เวอร์ชันชั่วคราวของ api_server.py สำหรับดูค่า "realtime" บนหน้า coater_dashboard.html
โดยยังไม่ต้องมี PostgreSQL พร้อมใช้งาน — อ่านค่าจาก PLC ตรง ๆ (read-only, ไม่เขียนกลับ)
ในเธรดพื้นหลังทุก POLL_INTERVAL_SEC วินาที แล้ว cache ผลไว้ใน memory

รองรับหลาย PLC/หลาย line พร้อมกัน — เลือก/สลับ IP ปลายทางได้จากหน้า dashboard โดยไม่ต้อง
restart server: หน้า dashboard เรียก POST /targets เพื่อเริ่ม polling IP ใหม่ แล้วเรียก
GET /latest?ip=<ip> เพื่อดูค่าล่าสุดของ line นั้น

เมื่อ PostgreSQL พร้อมแล้ว ให้เปลี่ยนไปใช้ plc_to_postgres.py (เก็บ log ถาวรลง DB)
คู่กับ api_server.py ตัวจริง (อ่านจาก DB) แทนไฟล์นี้

รัน:
    python -m uvicorn live_api_server:app --host 0.0.0.0 --port 8000
"""

import threading
import time
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from pycomm3 import LogixDriver

POLL_INTERVAL_SEC = 2.0

# รายชื่อ line ที่รู้จักล่วงหน้า — เพิ่ม/แก้ IP ของแต่ละ line ได้ตรงนี้
# หมายเหตุ: ตอน startup จะเริ่ม poll ให้อัตโนมัติเฉพาะ line ใน AUTO_START_LINES เท่านั้น
# (กันไม่ให้ยิง request ไปหา PLC ทุกเครื่องโดยไม่ได้ตั้งใจ) ส่วน line อื่นจะเริ่ม poll
# ก็ต่อเมื่อถูกเลือกจากหน้า dashboard (เรียก POST /targets)
KNOWN_LINES = {
    "10.232.145.11": "L1",
    "10.232.145.12": "L2",
    "10.232.145.13": "L3",
    "10.232.145.14": "L4",
    "10.232.145.15": "L5",
}
AUTO_START_LINES = ["10.232.145.13"]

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
]

app = FastAPI(title="Coater PLC Live Data API (no-DB, multi-line mode)")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)

_lock = threading.Lock()
# ip -> {"label": str, "cache": dict, "connected": bool, "error": str|None}
_targets = {}


class TargetIn(BaseModel):
    ip: str
    label: str | None = None


def poll_loop(ip: str):
    while True:
        with _lock:
            if ip not in _targets:
                return  # ถูกลบออกแล้ว หยุด thread นี้
        try:
            with LogixDriver(ip) as plc:
                with _lock:
                    if ip not in _targets:
                        return
                    _targets[ip]["connected"] = plc.connected
                while True:
                    with _lock:
                        if ip not in _targets:
                            return
                    ts = datetime.now(timezone.utc).isoformat()
                    results = plc.read(*TAGS)
                    snapshot = {}
                    for r in results:
                        if r.error:
                            continue
                        value = r.value
                        value_num = None
                        if isinstance(value, bool):
                            value_num = 1.0 if value else 0.0
                        elif isinstance(value, (int, float)):
                            value_num = float(value)
                        snapshot[r.tag] = {
                            "ts": ts,
                            "value_num": value_num,
                            "value_text": str(value),
                        }
                    with _lock:
                        if ip not in _targets:
                            return
                        _targets[ip]["cache"].update(snapshot)
                        _targets[ip]["error"] = None
                    time.sleep(POLL_INTERVAL_SEC)
        except Exception as e:
            with _lock:
                if ip not in _targets:
                    return
                _targets[ip]["connected"] = False
                _targets[ip]["error"] = str(e)
            time.sleep(5)  # รอแล้วลองเชื่อมต่อ PLC ใหม่


def start_target(ip: str, label: str | None = None):
    with _lock:
        if ip in _targets:
            return False
        _targets[ip] = {
            "label": label or KNOWN_LINES.get(ip, ip),
            "cache": {},
            "connected": False,
            "error": None,
        }
    t = threading.Thread(target=poll_loop, args=(ip,), daemon=True)
    t.start()
    return True


@app.on_event("startup")
def start_default_targets():
    for ip in AUTO_START_LINES:
        start_target(ip, KNOWN_LINES.get(ip))


@app.get("/known-lines")
def known_lines():
    """รายชื่อ line ทั้งหมดที่ตั้งไว้ล่วงหน้า (ไม่ว่าจะเริ่ม poll แล้วหรือยัง) — ใช้ทำ dropdown ให้ครบทุก line"""
    return KNOWN_LINES


@app.get("/targets")
def list_targets():
    """รายการ PLC/line ทั้งหมดที่กำลัง poll อยู่ พร้อมสถานะ — ใช้ทำ dropdown เลือก IP หน้า dashboard"""
    with _lock:
        return {
            ip: {
                "label": t["label"],
                "connected": t["connected"],
                "error": t["error"],
                "tag_count": len(t["cache"]),
            }
            for ip, t in _targets.items()
        }


@app.post("/targets")
def add_target(body: TargetIn):
    """เพิ่ม/สลับไปอ่าน PLC ที่ IP ใหม่ (เริ่ม polling ทันทีถ้ายังไม่เคยมี)"""
    ip = body.ip.strip()
    if not ip:
        raise HTTPException(status_code=400, detail="ต้องระบุ ip")
    started = start_target(ip, body.label)
    return {"ip": ip, "started": started, "already_existed": not started}


@app.delete("/targets/{ip}")
def remove_target(ip: str):
    with _lock:
        if ip not in _targets:
            raise HTTPException(status_code=404, detail="ไม่พบ target นี้")
        del _targets[ip]
    return {"ip": ip, "removed": True}


@app.get("/latest")
def latest(ip: str | None = None):
    """
    คืนค่าล่าสุดของ PLC ที่ ip ที่ระบุ (ถ้าไม่ระบุ ใช้ target แรกที่มี)
    ตัวอย่าง: /latest?ip=10.232.145.13
    """
    with _lock:
        if not _targets:
            raise HTTPException(status_code=503, detail="ยังไม่มี target ให้อ่าน")
        target_ip = ip or next(iter(_targets))
        if target_ip not in _targets:
            raise HTTPException(status_code=404, detail=f"ไม่พบ target {target_ip} — เรียก POST /targets ก่อน")
        return dict(_targets[target_ip]["cache"])


@app.get("/health")
def health(ip: str | None = None):
    with _lock:
        if not _targets:
            return {"status": "ok", "targets": 0}
        target_ip = ip or next(iter(_targets))
        t = _targets.get(target_ip)
        if not t:
            raise HTTPException(status_code=404, detail=f"ไม่พบ target {target_ip}")
        return {"status": "ok", "ip": target_ip, "plc_connected": t["connected"], "error": t["error"]}
