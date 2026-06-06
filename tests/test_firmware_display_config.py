import unittest
from pathlib import Path


class FirmwareDisplayConfigTests(unittest.TestCase):
    def test_rgb565_source_buffer_uses_matching_byte_order(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")

        self.assertIn("M5.Display.setSwapBytes(true);", source)

    def test_animation_frame_does_not_clear_whole_screen(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        draw_frame = source.split("void drawFrame() {", 1)[1].split("\n}\n\nvoid nextState()", 1)[0]
        dynamic_dashboard = source.split("void drawDashboardDynamics", 1)[1].split(
            "\n}\n\nvoid drawDashboardStatic", 1
        )[0]

        self.assertNotIn("fillScreen", draw_frame)
        self.assertIn("drawDashboardDynamics(now);", draw_frame)
        self.assertNotIn("fillRect(52, 174, 370, 264", dynamic_dashboard)
        self.assertNotIn("fillRect(52, 216, 370, 222", dynamic_dashboard)
        self.assertIn("drawUsageRow(258", dynamic_dashboard)
        self.assertNotIn("g_next_dashboard_ms", source)

    def test_dashboard_uses_large_watch_readable_text(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        static_dashboard = source.split("void drawDashboardStatic() {", 1)[1].split(
            "\n}\n\nbool readFrameFile", 1
        )[0]

        self.assertIn("M5.Display.setTextSize(2);", static_dashboard)
        self.assertIn('"MODEL"', static_dashboard)
        self.assertIn('"EFFORT"', static_dashboard)
        self.assertIn("drawCenteredTextAt(label_center_x", source)
        self.assertIn('"Live Metrics"', static_dashboard)
        self.assertIn('"Activity"', static_dashboard)
        self.assertIn("constexpr int kLeftPanelArcCenterX = 100;", source)
        self.assertIn("constexpr int kLeftPanelTextCenterX = 72;", source)
        self.assertIn("constexpr int kRightPanelCenterX = 394;", source)
        self.assertIn("constexpr int kRightPanelArcCenterX = 376;", source)
        self.assertIn('drawTopPanelStatic(kLeftPanelArcCenterX, kLeftPanelTextCenterX, "MODEL"', source)
        self.assertIn('drawTopPanelStatic(kRightPanelArcCenterX, kRightPanelCenterX, "EFFORT"', source)
        self.assertIn("drawCenteredTextAt(kLeftPanelTextCenterX, 174, g_usage.model", source)
        self.assertIn("constexpr int kMetricBarX = 276;", source)
        self.assertIn('drawCenteredTextAt(kScreenCenter, 326, "Activity"', source)

    def test_footer_shows_clock_and_right_shifted_stable_battery(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        draw_footer = source.split("void drawFooterStatus(uint32_t now) {", 1)[1].split(
            "\n}\n\nvoid drawPageIndicator", 1
        )[0]

        self.assertIn("char clock[40];", source)
        self.assertIn('copyValue(g_usage.clock, sizeof(g_usage.clock), "--月--日 -- --:--:--");', source)
        self.assertIn('strcmp(key, "clock") == 0', source)
        self.assertIn('strcmp(key, "clockTs") == 0', source)
        self.assertIn('strcmp(key, "tzMin") == 0', source)
        self.assertIn("constexpr int kFooterClockX = 106;", source)
        self.assertIn("constexpr int kFooterBatteryX = 276;", source)
        self.assertIn("void drawFooterStatus(uint32_t now) {", source)
        self.assertNotIn("refreshClockText(now);", draw_footer)
        self.assertNotIn("gmtime_r(&local_epoch, &local_time);", source)
        self.assertIn("M5.Display.setFont(&fonts::efontCN_12);", source)
        self.assertIn("M5.Display.setFont(&fonts::Font0);", source)
        self.assertIn("readStableBatteryPercent(now)", source)
        self.assertIn("constexpr uint32_t kBatterySampleIntervalMs = 30000;", source)
        self.assertIn("constexpr int kBatteryNoisePercent = 2;", source)
        self.assertIn("g_displayed_battery_percent", source)
        self.assertNotIn("battery = 0;", source)

    def test_firmware_accepts_codex_usage_sync_packets(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")

        self.assertIn('strncmp(g_serial_line, "CUX|", 4)', source)
        self.assertIn("processSerialInput();", source)

    def test_firmware_rejects_corrupted_usage_fields(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        apply_field = source.split("void applyUsageField(const char* key, const char* value) {", 1)[
            1
        ].split("\n}\n\nvoid applyUsageFields", 1)[0]

        self.assertIn("bool isValidTokenValue", source)
        self.assertIn("bool isValidModelValue", source)
        self.assertIn("bool isValidEffortValue", source)
        self.assertIn("bool isValidClockEpoch", source)
        self.assertIn("bool isValidTimezoneOffsetMinutes", source)
        self.assertIn("if (isValidModelValue(value))", apply_field)
        self.assertIn("if (isValidEffortValue(value))", apply_field)
        self.assertIn("if (isValidTokenValue(value, sizeof(g_usage.mode) - 1))", apply_field)
        self.assertIn("isValidClockEpoch(parsed_epoch)", apply_field)
        self.assertIn("isValidTimezoneOffsetMinutes(parsed_offset)", apply_field)
        self.assertNotIn("g_usage.clock_synced = g_usage.clock_epoch > 0;", source)

    def test_firmware_supports_wifi_http_sync(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")

        self.assertIn("#include <WiFi.h>", source)
        self.assertIn("#include <HTTPClient.h>", source)
        self.assertIn("#include <Preferences.h>", source)
        self.assertIn("fetchUsageOverHttp", source)
        self.assertIn('strncmp(g_serial_line, "WIFI|", 5)', source)
        self.assertIn("constexpr uint32_t kWifiFetchIntervalMs = 15000;", source)

    def test_wifi_logs_do_not_print_ssid_or_password(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")

        self.assertNotIn("ssid=%s", source)
        self.assertNotIn("pass=%s", source)
        self.assertNotIn("wifi=configured ssid", source)

    def test_firmware_supports_ble_sync_without_wifi_login(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")

        self.assertIn("#include <BLEDevice.h>", source)
        self.assertIn("Codex StopWatch", source)
        self.assertIn("UsageBleCallbacks", source)
        self.assertIn("UsageServerCallbacks", source)
        self.assertIn("BLEDevice::startAdvertising();", source)
        self.assertIn("g_ble_line", source)
        self.assertIn("processBleBytes", source)
        self.assertIn("setupBleSync();", source)

    def test_ble_field_mode_is_committed_atomically_and_rejects_protocol_fragments(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        process_ble_line = source.split("void processBleLine()", 1)[1].split(
            "\n}\n\nvoid processBleBytes", 1
        )[0]

        self.assertIn("char g_ble_packet[kLineBufferSize]", source)
        self.assertIn("appendBleField(payload)", process_ble_line)
        self.assertIn('strcmp(payload, "commit=1") == 0', process_ble_line)
        self.assertIn("applyUsagePacket(g_ble_packet)", process_ble_line)
        self.assertNotIn("applyUsageFields(payload);", process_ble_line)
        self.assertIn("bool hasProtocolFragment", source)
        self.assertIn('strcmp(value, "CUX") == 0', source)
        self.assertIn('strstr(value, "CUX|") != nullptr', source)

    def test_firmware_supports_swipe_task_status_page(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        apply_field = source.split("void applyUsageField(const char* key, const char* value) {", 1)[
            1
        ].split("\n}\n\nvoid applyUsageFields", 1)[0]
        draw_frame = source.split("void drawFrame() {", 1)[1].split("\n}\n\nvoid applyUsageField", 1)[0]

        self.assertIn("constexpr size_t kLineBufferSize = 1536;", source)
        self.assertIn("enum class ScreenPage", source)
        self.assertIn("constexpr int kPageCount = 2;", source)
        self.assertIn("ScreenPage g_current_page", source)
        self.assertIn("void handleTouchNavigation()", source)
        self.assertIn("M5.Touch.getDetail()", source)
        self.assertIn("touch.wasFlicked()", source)
        self.assertIn("touch.distanceX()", source)
        self.assertIn("switchPage(", source)
        self.assertIn("void drawTaskStatusPage", source)
        self.assertIn("drawPageIndicator", source)
        self.assertIn("char title[96];", source)
        self.assertIn("char status[16];", source)
        self.assertIn("char body[160];", source)
        self.assertIn("char age[16];", source)
        self.assertIn('strcmp(key, "taskTitle") == 0', apply_field)
        self.assertIn('strcmp(key, "taskStatus") == 0', apply_field)
        self.assertIn('strcmp(key, "taskBody") == 0', apply_field)
        self.assertIn('strcmp(key, "taskAge") == 0', apply_field)
        self.assertIn("ScreenPage::kDashboard", draw_frame)
        self.assertIn("ScreenPage::kTaskStatus", draw_frame)
        self.assertIn("handleTouchNavigation();", source)
        self.assertIn("char packet[kLineBufferSize];", source)

    def test_task_status_page_supports_multiple_tasks_and_vertical_swipe(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        apply_field = source.split("void applyUsageField(const char* key, const char* value) {", 1)[
            1
        ].split("\n}\n\nvoid applyUsageFields", 1)[0]
        draw_task_page = source.split("void drawTaskStatusPage", 1)[1].split(
            "\n}\n\nvoid drawTaskPetFrame", 1
        )[0]
        handle_touch = source.split("void handleTouchNavigation()", 1)[1].split(
            "\n}\n\nvoid applyUsageField", 1
        )[0]

        self.assertIn("constexpr int kMaxTasks = 4;", source)
        self.assertIn("struct TaskData", source)
        self.assertIn("TaskData g_tasks[kMaxTasks]", source)
        self.assertIn("uint8_t g_task_count", source)
        self.assertIn("uint8_t g_task_index", source)
        self.assertIn('strcmp(key, "taskCount") == 0', apply_field)
        self.assertIn("applyIndexedTaskField(key, value)", apply_field)
        self.assertIn("void switchTask(int direction)", source)
        switch_task = source.split("void switchTask(int direction)", 1)[1].split(
            "\n}\n\nvoid handleTouchNavigation", 1
        )[0]
        self.assertIn("if (next < 0 || next >= static_cast<int>(g_task_count))", switch_task)
        self.assertNotIn("% g_task_count", switch_task)
        self.assertIn("switchTask(dy < 0 ? 1 : -1);", handle_touch)
        self.assertIn("const TaskData& task = currentTask();", draw_task_page)
        self.assertIn("g_task_index + 1", draw_task_page)

    def test_task_status_title_is_clipped_inside_card(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        draw_title = source.split("void drawTaskTitle", 1)[1].split(
            "\n}\n\nvoid drawTaskStatusPage", 1
        )[0]

        self.assertIn("M5.Display.setClipRect(78, 102, 286, 30);", draw_title)
        self.assertIn("M5.Display.clearClipRect();", draw_title)

    def test_task_status_page_does_not_full_redraw_on_animation_frame(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        draw_frame = source.split("void drawFrame() {", 1)[1].split(
            "\n}\n\nvoid switchPage", 1
        )[0]
        draw_task_page = source.split("void drawTaskStatusPage", 1)[1].split(
            "\n}\n\nvoid drawHeaderStatus", 1
        )[0]

        self.assertIn("void drawTaskPetFrame()", source)
        draw_task_pet = source.split("void drawTaskPetFrame()", 1)[1].split(
            "\n}\n\nvoid drawHeaderStatus", 1
        )[0]
        self.assertNotIn("drawTaskStatusPage(now, true)", draw_frame)
        self.assertIn("drawTaskStatusPage(now);", draw_frame)
        self.assertIn("drawTaskPetFrame();", draw_frame)
        self.assertIn("const bool full_redraw = force || g_page_dirty || g_usage.dirty;", draw_task_page)
        self.assertIn("if (!full_redraw)", draw_task_page)
        self.assertIn("drawFooterStatus(now);", draw_task_page)
        self.assertIn("return;", draw_task_page)
        self.assertNotIn("fillScreen", draw_task_pet)
        self.assertNotIn("fillRect", draw_task_pet)

    def test_settings_overlay_supports_ab_toggle_and_touch_sliders(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        loop_body = source.split("void loop() {", 1)[1].split("\n}\n", 1)[0]
        draw_frame = source.split("void drawFrame() {", 1)[1].split(
            "\n}\n\nvoid switchPage", 1
        )[0]

        self.assertIn("struct SettingsData", source)
        self.assertIn("SettingsData g_settings", source)
        self.assertIn("bool g_settings_active", source)
        self.assertIn("uint8_t screen_timeout_index;", source)
        self.assertIn("bool g_screen_dimmed", source)
        self.assertIn("uint32_t g_last_interaction_ms", source)
        self.assertIn("constexpr uint8_t kDefaultBrightness = 96;", source)
        self.assertIn("constexpr uint8_t kDefaultVolume = 64;", source)
        self.assertIn("constexpr uint8_t kDefaultScreenTimeoutIndex = 1;", source)
        self.assertIn("constexpr uint8_t kScreenTimeoutNeverIndex = 3;", source)
        self.assertIn("constexpr uint32_t kScreenTimeoutOptionsMs[]", source)
        self.assertIn('"1分钟"', source)
        self.assertIn('"5分钟"', source)
        self.assertIn('"10分钟"', source)
        self.assertIn('"永不"', source)
        self.assertIn("void drawSettingsPage()", source)
        self.assertIn("void handleSettingsTouch()", source)
        self.assertIn("void drawScreenTimeoutOptions()", source)
        self.assertIn("uint8_t screenTimeoutIndexFromTouchX", source)
        self.assertIn("uint8_t valueFromSliderX", source)
        self.assertIn("void toggleSettingsMode()", source)
        self.assertIn("void handleSettingsButtonCombo(uint32_t now)", source)
        self.assertIn("void handleScreenTimeout(uint32_t now)", source)
        self.assertIn("bool wakeScreenFromTouch(uint32_t now)", source)
        self.assertIn("M5.BtnA.isPressed() && M5.BtnB.isPressed()", source)
        self.assertIn("g_settings_combo_latched", source)
        self.assertIn("M5.Display.setBrightness(0);", source)
        self.assertIn("M5.Display.setBrightness(g_settings.brightness);", source)
        self.assertIn("M5.Speaker.setVolume(g_settings.volume);", source)
        self.assertIn('g_preferences.getUChar("brightness"', source)
        self.assertIn('g_preferences.putUChar("brightness"', source)
        self.assertIn('g_preferences.getUChar("volume"', source)
        self.assertIn('g_preferences.putUChar("volume"', source)
        self.assertIn('g_preferences.getUChar("screenTimeout"', source)
        self.assertIn('g_preferences.putUChar("screenTimeout"', source)
        self.assertIn("drawSettingsPage();", draw_frame)
        self.assertIn("handleSettingsButtonCombo(now);", loop_body)
        self.assertIn("wakeScreenFromTouch(now)", loop_body)
        self.assertIn("handleScreenTimeout(now);", loop_body)
        self.assertIn("if (g_settings_active)", loop_body)
        self.assertIn("handleSettingsTouch();", loop_body)

    def test_dimmed_screen_pauses_rendering_and_wake_repaints(self) -> None:
        source = Path("src/main.cpp").read_text(encoding="utf-8")
        loop_body = source.split("void loop() {", 1)[1].split("\n}\n", 1)[0]
        self.assertIn("if (g_screen_dimmed) {", loop_body)
        dimmed_block = loop_body.split("if (g_screen_dimmed) {", 1)[1].split(
            "\n  }\n\n  handleSettingsButtonCombo", 1
        )[0]
        wake_body = source.split("bool wakeScreenFromTouch(uint32_t now) {", 1)[1].split(
            "\n}\n\nvoid handleScreenTimeout", 1
        )[0]

        self.assertIn("if (wakeScreenFromTouch(now))", loop_body)
        self.assertIn("handleWifi(now);", dimmed_block)
        self.assertIn("delay(50);", dimmed_block)
        self.assertIn("return;", dimmed_block)
        self.assertNotIn("drawFrame();", dimmed_block)
        self.assertNotIn("drawDashboardDynamics", dimmed_block)
        self.assertNotIn("drawTaskStatusPage", dimmed_block)
        self.assertNotIn("g_frame_index = (g_frame_index + 1)", dimmed_block)
        self.assertIn("M5.Display.setBrightness(g_settings.brightness);", wake_body)
        self.assertIn("drawFrame();", wake_body)
        self.assertIn(
            "g_next_frame_ms = now + kStates[g_state_index].durations_ms[g_frame_index];",
            wake_body,
        )


if __name__ == "__main__":
    unittest.main()
