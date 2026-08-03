"""
monitor_realtime.py
--------------------
ดูค่า tag จาก PLC Allen-Bradley แบบ realtime บน console (read-only, ไม่เขียนกลับ PLC
และไม่เก็บลง database) — ใช้เช็คค่าไว ๆ ก่อนต่อ pipeline เข้า PostgreSQL

รัน (วนอ่านทุก 2 วินาทีไม่จำกัด, กด Ctrl+C เพื่อหยุด):
    python monitor_realtime.py

กำหนด IP ปลายทาง/interval/จำนวนรอบเอง:
    python monitor_realtime.py --ip 10.232.145.13 --interval 2 --count 0
    python monitor_realtime.py --ip 10.232.146.13 --interval 5 --count 10   (เช่น Coater Line อื่น, จำกัด 10 รอบ)
"""

import argparse
import os
import time
from datetime import datetime, timezone

from pycomm3 import LogixDriver

DEFAULT_PLC_IP = "10.232.145.13"  # Coater Line 3
DEFAULT_INTERVAL_SEC = 2.0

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


def parse_args():
    p = argparse.ArgumentParser(description="Realtime read-only monitor สำหรับ PLC Allen-Bradley")
    p.add_argument("--ip", default=DEFAULT_PLC_IP, help=f"IP ของ PLC ปลายทาง (default: {DEFAULT_PLC_IP})")
    p.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_SEC, help="วินาทีต่อรอบ (default: 2)")
    p.add_argument("--count", type=int, default=0, help="จำนวนรอบที่จะอ่าน (0 = ไม่จำกัด, วนจนกด Ctrl+C)")
    return p.parse_args()


def render(plc_ip, results, cycle):
    os.system("cls" if os.name == "nt" else "clear")
    ts = datetime.now(timezone.utc).isoformat()
    print(f"REALTIME MONITOR — PLC {plc_ip}  |  รอบที่ {cycle}  |  {ts}")
    print("(read-only — ไม่มีการเขียนค่ากลับ PLC)")
    print(f"{'TAG':<55} {'VALUE':<20} STATUS")
    print("-" * 90)
    ok, failed = 0, 0
    for r in results:
        if r.error:
            print(f"{r.tag:<55} {'-':<20} ERROR: {r.error}")
            failed += 1
        else:
            print(f"{r.tag:<55} {str(r.value):<20} OK")
            ok += 1
    print("-" * 90)
    print(f"อ่านสำเร็จ {ok} tag, ผิดพลาด {failed} tag  |  กด Ctrl+C เพื่อหยุด")


def main():
    args = parse_args()
    print(f"กำลังเชื่อมต่อ PLC ที่ {args.ip} ...")

    with LogixDriver(args.ip) as plc:
        if not plc.connected:
            print("เชื่อมต่อ PLC ไม่สำเร็จ ตรวจสอบ IP/network")
            return

        cycle = 0
        try:
            while args.count == 0 or cycle < args.count:
                cycle += 1
                loop_start = time.time()
                results = plc.read(*TAGS)
                render(args.ip, results, cycle)

                elapsed = time.time() - loop_start
                time.sleep(max(0, args.interval - elapsed))
        except KeyboardInterrupt:
            print("\nหยุดการ monitor ตามคำสั่งผู้ใช้ (Ctrl+C)")


if __name__ == "__main__":
    main()
