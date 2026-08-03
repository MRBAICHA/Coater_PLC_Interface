"""
test_read_plc.py
------------------
ทดสอบอ่านค่า tag จาก PLC Allen-Bradley อย่างเดียว (read-only, ไม่มีการเขียนค่าใด ๆ กลับไปที่ PLC
และไม่เก็บลง database) ใช้เช็คว่าเชื่อมต่อได้และ tag name ถูกต้องก่อนรันตัวเก็บ log จริง

รัน:
    python test_read_plc.py
"""

from datetime import datetime, timezone
from pycomm3 import LogixDriver

PLC_IP = "10.232.145.13"  # Coater Line 3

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


def main():
    print(f"กำลังเชื่อมต่อ PLC ที่ {PLC_IP} (Coater Line 3) ...")
    with LogixDriver(PLC_IP) as plc:
        if not plc.connected:
            print("เชื่อมต่อ PLC ไม่สำเร็จ ตรวจสอบ IP/network")
            return

        info = plc.info
        print(f"เชื่อมต่อสำเร็จ: {info.get('product_name', 'unknown')} "
              f"(rev {info.get('revision', '?')}, keyswitch: {info.get('keyswitch', '?')})")

        ts = datetime.now(timezone.utc).isoformat()
        print(f"\nอ่านค่า {len(TAGS)} tag ณ เวลา {ts}\n")
        print(f"{'TAG':<55} {'VALUE':<20} STATUS")
        print("-" * 90)

        results = plc.read(*TAGS)
        ok, failed = 0, 0
        for r in results:
            if r.error:
                print(f"{r.tag:<55} {'-':<20} ERROR: {r.error}")
                failed += 1
            else:
                print(f"{r.tag:<55} {str(r.value):<20} OK")
                ok += 1

        print("-" * 90)
        print(f"สรุป: อ่านสำเร็จ {ok} tag, ผิดพลาด {failed} tag")


if __name__ == "__main__":
    main()
