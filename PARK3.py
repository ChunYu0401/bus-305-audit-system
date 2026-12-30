from collections import deque
import csv
import random


class Bus305AuditSystem:

    def __init__(self, station_name="巨業交通大甲站 / 文武公園調度站"):
        self.station_name = station_name
        self.grace_minutes = 5             # 前後 5 分鐘內發車無罰則
        self.missed_threshold = 15         # 超過 15 分鐘未發視為嚴重漏班
        self.delay_penalty_per_min = 100   # 逾時/早發每分鐘罰鍰 (NT$)
        self.missed_penalty = 3000         # 漏班定額罰鍰 (NT$)

        # 獨立模擬時鐘：預設早上 06:00 (以當天總分鐘數計算，脫鉤電腦本地時間)
        self.sim_minutes = 6 * 60

        # 資料結構 1：Set (O(1)) - 14 輛 305 系列專屬核定車牌
        self.authorized_plates = {
            "EAL-2039", "EAL-2051", "EAL-2052", "EAL-2053",
            "EAL-2055", "EAL-2057", "EAL-2058", "EAL-2059",
            "EAL-2060", "EAL-2072", "EAL-2073", "EAL-2075",
            "EAL-2076", "EAL-2077"
        }

        # 不能行駛 305區 的車輛（固定駐地臺中，僅跑 E / W / 主）
        self.no_zone_route_plates = {"EAL-2058", "EAL-2060"}

        # 資料結構 2：Hash Table (dict) - 場內待命車輛 & 在途待回站車輛
        self.buses_in_station = {}
        self.on_road_buses = {}  # {plate: {"route": ..., "return_min": ..., "note": ...}}

        # 資料結構 3：Queue (deque) - FIFO 發車排班佇列
        self.dispatch_queue = deque()

        # 資料結構 4：Stack (list) - LIFO 進站操作紀錄，支援撤銷誤刷
        self.entry_history_stack = []

        # 資料結構 5：List / Set - 稽核紀錄、通報日誌、已發車班次追蹤
        self.audit_records = []
        self.alert_logs = []
        self.dispatched_trips = set()

        # 平日示範班表（可依實際需要自行增減）
        self.timetable = {
            "305主": ["06:00", "06:30", "07:00", "07:30", "08:00", "08:30", "09:00", "10:00"],
            "305區": ["05:50", "17:15", "19:00"],
            "305E": ["06:20", "07:10"],
            "305W": ["06:40", "17:10"],
        }

        # 載入 06:00 真實場站初始配置
        self._load_default_buses()

    # ---------- 時間轉換小工具 ----------
    def _to_hhmm(self, total_min):
        total_min %= 1440
        return f"{total_min // 60:02d}:{total_min % 60:02d}"

    def _to_minutes(self, hhmm_str):
        h, m = hhmm_str.strip().split(":")
        return int(h) * 60 + int(m)

    def current_time_str(self):
        return self._to_hhmm(self.sim_minutes)

    def advance_time(self, mins):
        """快轉模擬時鐘，並自動讓時間到的在途公車回站"""
        self.sim_minutes += mins
        print(f"\n[模擬時鐘快轉 +{mins} 分鐘] 目前系統時間：{self.current_time_str()}")

        returned = []
        for plate, info in list(self.on_road_buses.items()):
            if self.sim_minutes >= info["return_min"]:
                returned.append((plate, info["route"]))

        for plate, route in returned:
            self.on_road_buses.pop(plate)
            if plate not in self.buses_in_station:
                next_route = self._pick_route_for_bus(plate)
                self.buses_in_station[plate] = {
                    "route": next_route,
                    "entry_time": self.current_time_str()
                }
                self.dispatch_queue.append(plate)
                self.entry_history_stack.append(plate)
                print(
                    f"[系統自動回站] {plate} (原 {route}) 已完成勤務，"
                    f"於 {self.current_time_str()} 自動進站並排入 Queue 隊尾 (下趟待命: {next_route})！"
                )

    # ---------- 車輛與路線規則 ----------
    def _is_route_allowed(self, plate, route):
        """檢查該車牌是否允許行駛指定路線"""
        if plate in self.no_zone_route_plates and route == "305區":
            return False
        return True

    def _pick_route_for_bus(self, plate):
        """依配車限制隨機指派下趟任務路線"""
        if plate in self.no_zone_route_plates:
            return random.choice(["305主", "305E", "305W"])
        return random.choice(["305主", "305區"])

    # ---------- 初始化 06:00 真實配置 ----------
    def _load_default_buses(self):
        in_depot_defaults = [
            ("EAL-2039", "305主"), ("EAL-2051", "305主"),
            ("EAL-2053", "305主"), ("EAL-2055", "305主"),
            ("EAL-2057", "305主"), ("EAL-2059", "305主"),
            ("EAL-2072", "305主"), ("EAL-2073", "305主"),
            ("EAL-2075", "305主"), ("EAL-2076", "305主"),
            ("EAL-2077", "305主"),
        ]
        for plate, route in in_depot_defaults:
            self.buses_in_station[plate] = {"route": route, "entry_time": self.current_time_str()}
            self.dispatch_queue.append(plate)
            self.entry_history_stack.append(plate)

        # 標記 05:50 的 305區已發車，避免 06:00 掃描漏班時誤報
        self.dispatched_trips.add("305區-05:50")

        # 場外 3 輛的預設在途狀態與預計抵達大甲站時間
        self.on_road_buses = {
            "EAL-2058": {
                "route": "305W",
                "return_min": self.sim_minutes + random.randint(90, 120),
                "note": "午夜停臺中，早班執行 305W 往大甲"
            },
            "EAL-2060": {
                "route": "305W",
                "return_min": self.sim_minutes + random.randint(90, 120),
                "note": "午夜停臺中，早班執行 305W 往大甲"
            },
            "EAL-2052": {
                "route": "305區",
                "return_min": self.sim_minutes + random.randint(60, 90),
                "note": "05:50 已發車執行 305區"
            },
        }

    def _get_next_scheduled(self, route):
        for t in self.timetable.get(route, []):
            if f"{route}-{t}" not in self.dispatched_trips:
                return t
        return None

    def _send_dual_alert(self, route, sched, plate, reason, fine):
        self.alert_logs.append({
            "time": self.current_time_str(),
            "route": route, "scheduled": sched,
            "plate": plate, "reason": reason, "fine": fine
        })
        print(
            f">>> [雙向通報 -> 巨業交通 & 市府交通局] "
            f"[{route}] 表定 {sched} | {plate} | {reason} | 罰鍰 NT${fine}"
        )

    # ---------- 核心功能 ----------
    def bus_enter(self, plate=None, route=None):
        if not plate:
            available = list(self.authorized_plates - set(self.buses_in_station.keys()))
            if not available:
                print("[提示] 14 輛核定公車目前全部都在場內！")
                return
            plate = random.choice(available)
        else:
            plate = plate.strip().upper()

        if plate not in self.authorized_plates:
            print(f"[稽核阻擋] {plate} 非 305 系列核定車牌！")
            return

        if plate in self.buses_in_station:
            print(f"[重複阻擋] {plate} 已在站內待命，禁止重複進場！")
            return

        # 若手動提前刷進場，從在途清單移除避免後續自動回站重複觸發
        road_info = self.on_road_buses.pop(plate, None)
        assigned_route = route or (road_info["route"] if road_info else self._pick_route_for_bus(plate))

        # 路線限制防呆
        if not self._is_route_allowed(plate, assigned_route):
            print(f"[調度提醒] {plate} 平時不行駛 305區，系統已自動改登記為 305主。")
            assigned_route = "305主"

        self.buses_in_station[plate] = {"route": assigned_route, "entry_time": self.current_time_str()}
        self.dispatch_queue.append(plate)
        self.entry_history_stack.append(plate)
        print(
            f"[回站成功] {plate} ({assigned_route}) | "
            f"進站時間：{self.current_time_str()} | 場內：{len(self.buses_in_station)}/14"
        )

    def undo_last_entry(self):
        if not self.entry_history_stack:
            print("[撤銷失敗] 沒有可撤銷的進站紀錄。")
            return
        last_plate = self.entry_history_stack.pop()
        if last_plate in self.buses_in_station:
            self.buses_in_station.pop(last_plate)
            if last_plate in self.dispatch_queue:
                self.dispatch_queue.remove(last_plate)
            print(f"[撤銷成功] 已移除誤刷進站的 {last_plate}")
        else:
            print(f"[無法撤銷] {last_plate} 已經發車離站。")

    def bus_depart(self, plate=None, route_override=None):
        """依模擬時鐘發車並比對下一班表定時間，同時排定自動回站時間"""
        if not plate:
            if not self.dispatch_queue:
                print("[發車阻擋] 目前站內無待命公車！")
                return
            plate = self.dispatch_queue[0]
        else:
            plate = plate.strip().upper()

        if plate not in self.buses_in_station:
            print(f"[幽靈班次阻擋] 查無 {plate} 在站內，禁止虛報發車！")
            self._send_dual_alert("未知", self.current_time_str(), plate, "無進站紀錄卻回報發車", 0)
            return

        info = self.buses_in_station[plate]
        route = route_override or info["route"]

        # 路線限制防呆
        if not self._is_route_allowed(plate, route):
            print(f"[發車提醒] {plate} 平時不行駛 305區，系統已自動改為 305主 發車。")
            route = "305主"

        self.buses_in_station.pop(plate)
        if plate in self.dispatch_queue:
            self.dispatch_queue.remove(plate)

        sched = self._get_next_scheduled(route) or self.current_time_str()
        actual = self.current_time_str()

        diff = self._to_minutes(actual) - self._to_minutes(sched)
        if -self.grace_minutes <= diff <= self.grace_minutes:
            status, fine = "準點發車", 0
        elif diff > self.missed_threshold:
            status, fine = "嚴重漏班(逾時)", self.missed_penalty
        elif diff > self.grace_minutes:
            status, fine = "逾時發車", (diff - self.grace_minutes) * self.delay_penalty_per_min
        else:
            status, fine = "異常早發", (abs(diff) - self.grace_minutes) * self.delay_penalty_per_min

        # 記錄已發車班次 & 排定自動回站時間
        self.dispatched_trips.add(f"{route}-{sched}")
        if route == "305主":
            trip_duration = random.randint(210, 240)  # 3.5 ~ 4 小時
        elif route in ("305E", "305W"):
            trip_duration = random.randint(90, 120)   # 1.5 ~ 2 小時
        else:
            trip_duration = random.randint(60, 90)    # 區間車

        self.on_road_buses[plate] = {
            "route": route,
            "return_min": self.sim_minutes + trip_duration,
            "note": f"{actual} 發車執行 {route}"
        }

        self.audit_records.append({
            "route": route, "plate": plate, "scheduled": sched,
            "actual": actual, "diff_min": diff, "status": status, "fine": fine
        })

        print(f"\n--- [發車結算 | {plate} / {route}] ---")
        print(f"表定: {sched} | 實際: {actual} | 誤差: {diff:+d} 分鐘")
        print(f"結果: [{status}] | 罰鍰: NT$ {fine}")
        print(f"預計自動回站時間: {self._to_hhmm(self.sim_minutes + trip_duration)} (約 {trip_duration} 分鐘後)")
        if fine > 0:
            self._send_dual_alert(route, sched, plate, f"{status} (差 {diff:+d} 分)", fine)

    def check_missed_trips(self):
        """掃描目前時間點前已超過表定 15 分鐘卻未發車的漏班班次"""
        print(f"\n=== 掃描漏班 (目前模擬時間 {self.current_time_str()}) ===")
        found = 0
        for route, times in self.timetable.items():
            for sched in times:
                if f"{route}-{sched}" in self.dispatched_trips:
                    continue
                diff = self.sim_minutes - self._to_minutes(sched)
                if diff > self.missed_threshold:
                    found += 1
                    print(f"[漏班] {route} 表定 {sched} 未發車（已逾時 {diff} 分鐘）")
                    self._send_dual_alert(route, sched, "無派車", f"逾時 {diff} 分鐘未發車", self.missed_penalty)
        if found == 0:
            print("目前時間點沒有漏班班次。")

    def show_status(self):
        print(f"\n=== 場內待命清單 ({len(self.buses_in_station)}/14) | 模擬時間 {self.current_time_str()} ===")
        for idx, plate in enumerate(self.dispatch_queue, start=1):
            info = self.buses_in_station[plate]
            tag = " [禁跑區間]" if plate in self.no_zone_route_plates else ""
            print(f"{idx:2d}. [{info['route']}] {plate}{tag} (進站: {info['entry_time']})")

        outside = sorted(self.authorized_plates - set(self.buses_in_station.keys()))
        if outside:
            print(f"\n--- 目前場外 / 營運中 ({len(outside)} 輛) ---")
            for plate in outside:
                if plate in self.on_road_buses:
                    o = self.on_road_buses[plate]
                    ret_str = self._to_hhmm(o["return_min"])
                    print(f"- {plate}：{o['note']} (預計 {ret_str} 回大甲站)")
                else:
                    print(f"- {plate}：場外待命中")

    def show_report(self):
        total = len(self.audit_records)
        on_time = sum(1 for r in self.audit_records if r["status"] == "準點發車")
        fines = sum(r["fine"] for r in self.audit_records) + sum(
            a["fine"] for a in self.alert_logs if a["plate"] == "無派車"
        )
        rate = (on_time / total * 100) if total else 0
        print(f"\n=== 稽核報表 (模擬時間 {self.current_time_str()}) ===")
        print(f"已發車班次: {total} | 準點: {on_time} | 準點率: {rate:.1f}%")
        print(f"雙向通報次數: {len(self.alert_logs)} | 累計罰鍰: NT$ {fines}")

    def export_csv(self, filename="bus_305_audit.csv"):
        if not self.audit_records:
            print("[匯出失敗] 尚無發車紀錄。")
            return
        with open(filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(self.audit_records[0].keys()))
            writer.writeheader()
            writer.writerows(self.audit_records)
        print(f"[匯出成功] 已儲存至 {filename}")


if __name__ == "__main__":
    sys = Bus305AuditSystem()

    while True:
        print(f"\n==========================================")
        print(f"  305 稽核系統 | 模擬時鐘: 【 {sys.current_time_str()} 】")
        print(f"==========================================")
        print("1. 公車回站進場 (Enter 隨機補回場外車)")
        print("2. 公車發車出站 (Enter 依順位用模擬時鐘發車)")
        print("3. 時間快轉 (+10 分鐘)")
        print("4. 時間快轉 (+30 分鐘)")
        print("5. 掃描未發車漏班")
        print("6. 查看場內待命與場外動態 (預設 11/14)")
        print("7. 撤銷上一筆進場 (Stack Undo)")
        print("8. 查看報表與匯出 CSV")
        print("0. 離開")
        choice = input("請選擇: ").strip()

        if choice == "1":
            p = input("車牌 (Enter 隨機): ").strip() or None
            r = input("路線 (305主/305區/305E/305W，Enter 自動指派): ").strip() or None
            sys.bus_enter(p, r)
        elif choice == "2":
            p = input("車牌 (Enter 依順位發第一台): ").strip() or None
            r = input("指定路線 (305主/305區/305E/305W，Enter 依原指派): ").strip() or None
            sys.bus_depart(p, r)
        elif choice == "3":
            sys.advance_time(10)
        elif choice == "4":
            sys.advance_time(30)
        elif choice == "5":
            sys.check_missed_trips()
        elif choice == "6":
            sys.show_status()
        elif choice == "7":
            sys.undo_last_entry()
        elif choice == "8":
            sys.show_report()
            sys.export_csv()
        elif choice == "0":
            print("稽核系統已關閉。")
            break
        else:
            print("無效選項，請重新輸入。")