#include <Arduino.h>
#include <BLE2902.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <HTTPClient.h>
#include <LittleFS.h>
#include <M5Unified.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_heap_caps.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#include <time.h>

namespace {

constexpr int kFrameWidth = 104;
constexpr int kFrameHeight = 113;
constexpr size_t kFrameBytes = kFrameWidth * kFrameHeight * sizeof(uint16_t);
constexpr const char* kLittleFsPartitionLabel = "littlefs";
constexpr uint16_t kBlack = 0x0000;
constexpr uint16_t kWhite = 0xFFFF;
constexpr uint16_t kDim = 0x6B4D;
constexpr int kScreenCenter = 233;
constexpr int kPetX = kScreenCenter - (kFrameWidth / 2);
constexpr int kPetY = 92;
constexpr int kLeftPanelArcCenterX = 100;
constexpr int kLeftPanelTextCenterX = 72;
constexpr int kRightPanelCenterX = 394;
constexpr int kRightPanelArcCenterX = 376;
constexpr int kMetricLabelX = 66;
constexpr int kMetricValueX = 132;
constexpr int kMetricBarX = 276;
constexpr int kMetricBarWidth = 92;
constexpr int kMetricPercentX = 382;
constexpr int kFooterClockX = 106;
constexpr int kFooterY = 406;
constexpr int kFooterBatteryX = 276;
constexpr int kTaskPetX = 314;
constexpr int kTaskPetY = 284;
constexpr size_t kLineBufferSize = 1536;
constexpr int kPageCount = 2;
constexpr int kMaxTasks = 4;
constexpr int kSwipeThresholdX = 70;
constexpr int kSwipeThresholdY = 70;
constexpr uint32_t kSyncTimeoutMs = 45000;
constexpr uint32_t kWifiFetchIntervalMs = 15000;
constexpr uint32_t kWifiReconnectIntervalMs = 15000;
constexpr uint32_t kFooterRefreshIntervalMs = 1000;
constexpr uint32_t kBatterySampleIntervalMs = 30000;
constexpr int kBatteryNoisePercent = 2;
constexpr uint8_t kDefaultBrightness = 96;
constexpr uint8_t kDefaultVolume = 64;
constexpr uint8_t kDefaultScreenTimeoutIndex = 1;
constexpr uint8_t kScreenTimeoutNeverIndex = 3;
constexpr uint8_t kMinBrightness = 16;
constexpr uint8_t kMaxBrightness = 255;
constexpr int kSettingsSliderX = 104;
constexpr int kSettingsSliderWidth = 270;
constexpr int kSettingsBrightnessY = 168;
constexpr int kSettingsVolumeY = 252;
constexpr int kSettingsTimeoutY = 334;
constexpr int kSettingsSliderHitRadius = 42;
constexpr int kSettingsOptionX = 92;
constexpr int kSettingsOptionWidth = 68;
constexpr int kSettingsOptionGap = 8;
constexpr int kSettingsOptionHeight = 32;
constexpr uint32_t kSettingsToggleDebounceMs = 500;
constexpr uint32_t kSettingsSaveIntervalMs = 500;
constexpr uint32_t kScreenTimeoutOptionsMs[] = {60000, 300000, 600000, 0};
constexpr const char* kScreenTimeoutLabels[] = {"1分钟", "5分钟", "10分钟", "永不"};
constexpr const char* kBleDeviceName = "Codex StopWatch";
constexpr const char* kBleServiceUuid = "d8e8b15d-4f27-4b7a-91e0-0b9f6f2d8101";
constexpr const char* kBleCharacteristicUuid = "d8e8b15d-4f27-4b7a-91e0-0b9f6f2d8102";

struct AnimationState {
  const char* name;
  uint8_t frame_count;
  uint16_t durations_ms[8];
};

struct DashboardData {
  char model[18];
  char effort[8];
  char mode[12];
  char primary_label[8];
  char secondary_label[8];
  char clock[40];
  int primary_used_percent;
  int secondary_used_percent;
  int day_minutes;
  int week_minutes;
  int day_percent;
  int week_percent;
  bool synced;
  bool dirty;
  uint32_t last_sync_ms;
  time_t clock_epoch;
  int timezone_offset_minutes;
  bool clock_synced;
  uint32_t clock_sync_ms;
};

struct TaskData {
  char title[96];
  char status[16];
  char body[160];
  char age[16];
};

struct WifiConfig {
  char ssid[34];
  char password[66];
  char url[128];
  bool configured;
  uint32_t next_fetch_ms;
  uint32_t next_reconnect_ms;
};

struct SettingsData {
  uint8_t brightness;
  uint8_t volume;
  uint8_t screen_timeout_index;
  bool dirty;
};

enum class ScreenPage : uint8_t {
  kDashboard = 0,
  kTaskStatus = 1,
};

constexpr AnimationState kStates[] = {
    {"idle", 6, {280, 110, 110, 140, 140, 320, 0, 0}},
    {"running-right", 8, {120, 120, 120, 120, 120, 120, 120, 220}},
    {"running-left", 8, {120, 120, 120, 120, 120, 120, 120, 220}},
    {"waving", 4, {140, 140, 140, 280, 0, 0, 0, 0}},
    {"jumping", 5, {140, 140, 140, 140, 280, 0, 0, 0}},
    {"failed", 8, {140, 140, 140, 140, 140, 140, 140, 240}},
    {"waiting", 6, {150, 150, 150, 150, 150, 260, 0, 0}},
    {"running", 6, {120, 120, 120, 120, 120, 220, 0, 0}},
    {"review", 6, {150, 150, 150, 150, 150, 280, 0, 0}},
};

constexpr size_t kStateCount = sizeof(kStates) / sizeof(kStates[0]);

uint16_t* g_frame = nullptr;
size_t g_state_index = 0;
uint8_t g_frame_index = 0;
uint32_t g_next_frame_ms = 0;
uint32_t g_next_log_ms = 0;
uint32_t g_next_footer_refresh_ms = 0;
uint32_t g_next_battery_sample_ms = 0;
int g_displayed_battery_percent = -1;
bool g_paused = false;
bool g_ready = false;
bool g_dashboard_ready = false;
bool g_page_dirty = true;
ScreenPage g_current_page = ScreenPage::kDashboard;
uint8_t g_task_count = 1;
uint8_t g_task_index = 0;
char g_serial_line[kLineBufferSize] = {0};
size_t g_serial_line_length = 0;
char g_ble_line[kLineBufferSize] = {0};
size_t g_ble_line_length = 0;
char g_ble_packet[kLineBufferSize] = {0};
size_t g_ble_packet_length = 0;
bool g_ble_packet_active = false;
Preferences g_preferences;
WifiConfig g_wifi = {"", "", "", false, 0, 0};
SettingsData g_settings = {kDefaultBrightness, kDefaultVolume, kDefaultScreenTimeoutIndex, true};
bool g_settings_active = false;
bool g_settings_save_pending = false;
bool g_settings_combo_latched = false;
bool g_settings_ignore_single_buttons = false;
bool g_screen_dimmed = false;
uint32_t g_settings_last_toggle_ms = 0;
uint32_t g_settings_last_save_ms = 0;
uint32_t g_last_interaction_ms = 0;

DashboardData g_usage = {
    "gpt-5.5",
    "XHIGH",
    "fast",
    "5H",
    "WEEK",
    "--月--日 -- --:--:--",
    -1,
    -1,
    0,
    0,
    -1,
    -1,
    false,
    true,
    0,
    0,
    0,
    false,
    0,
};

TaskData g_tasks[kMaxTasks] = {
    {"等待 Codex 任务", "WAITING", "等待同步本机任务状态", "--"},
    {"--", "WAITING", "--", "--"},
    {"--", "WAITING", "--", "--"},
    {"--", "WAITING", "--", "--"},
};

uint16_t color(uint8_t red, uint8_t green, uint8_t blue) {
  return M5.Display.color565(red, green, blue);
}

int clampPercent(int value) {
  if (value < 0) {
    return -1;
  }
  if (value > 100) {
    return 100;
  }
  return value;
}

uint8_t clampByte(int value, uint8_t min_value, uint8_t max_value) {
  if (value < min_value) {
    return min_value;
  }
  if (value > max_value) {
    return max_value;
  }
  return static_cast<uint8_t>(value);
}

void copyValue(char* target, size_t size, const char* value) {
  if (size == 0) {
    return;
  }
  strncpy(target, value, size - 1);
  target[size - 1] = '\0';
}

int parseInteger(const char* value, int fallback) {
  if (value == nullptr || *value == '\0') {
    return fallback;
  }
  char* end = nullptr;
  const long parsed = strtol(value, &end, 10);
  if (end == value) {
    return fallback;
  }
  return static_cast<int>(parsed);
}

bool parseStrictInteger(const char* value, long* result) {
  if (value == nullptr || *value == '\0' || result == nullptr) {
    return false;
  }
  char* end = nullptr;
  const long parsed = strtol(value, &end, 10);
  if (end == value || *end != '\0') {
    return false;
  }
  *result = parsed;
  return true;
}

bool isTokenChar(char value) {
  return (value >= '0' && value <= '9') || (value >= 'A' && value <= 'Z') ||
         (value >= 'a' && value <= 'z') || value == '.' || value == '-' ||
         value == '_' || value == '+';
}

bool hasProtocolFragment(const char* value) {
  if (value == nullptr) {
    return true;
  }
  if (strcmp(value, "CUX") == 0 || strcmp(value, "CUX|") == 0 ||
      strncmp(value, "CUX|", 4) == 0 || strstr(value, "CUX|") != nullptr) {
    return true;
  }
  const size_t length = strlen(value);
  return length >= 4 && strcmp(value + length - 4, ".CUX") == 0;
}

bool isValidTokenValue(const char* value, size_t max_length) {
  if (value == nullptr || *value == '\0' || hasProtocolFragment(value)) {
    return false;
  }
  const size_t length = strlen(value);
  if (length > max_length) {
    return false;
  }
  for (size_t index = 0; index < length; ++index) {
    if (!isTokenChar(value[index])) {
      return false;
    }
  }
  return true;
}

bool isValidModelValue(const char* value) {
  return strcmp(value, "--") == 0 || isValidTokenValue(value, sizeof(g_usage.model) - 1);
}

bool isValidEffortValue(const char* value) {
  return strcmp(value, "--") == 0 || strcmp(value, "LOW") == 0 ||
         strcmp(value, "MEDIUM") == 0 || strcmp(value, "HIGH") == 0 ||
         strcmp(value, "XHIGH") == 0;
}

bool isValidClockEpoch(time_t epoch) {
  return epoch >= static_cast<time_t>(1700000000) &&
         epoch <= static_cast<time_t>(2140000000);
}

bool isValidTimezoneOffsetMinutes(int value) {
  return value >= -720 && value <= 840;
}

bool isValidClockText(const char* value) {
  return value != nullptr && *value != '\0' && strlen(value) < sizeof(g_usage.clock) &&
         !hasProtocolFragment(value) && strstr(value, "月") != nullptr &&
         strstr(value, "日") != nullptr &&
         strchr(value, ':') != nullptr;
}

bool isValidTextValue(const char* value, size_t max_length) {
  if (value == nullptr || *value == '\0' || strlen(value) >= max_length ||
      hasProtocolFragment(value)) {
    return false;
  }
  for (size_t index = 0; value[index] != '\0'; ++index) {
    if (value[index] == '\r' || value[index] == '\n' || value[index] == '|') {
      return false;
    }
  }
  return true;
}

void rejectUsageField(const char* key, const char* value) {
  Serial.printf("sync=reject key=%s value=%s\n", key, value);
}

TaskData& currentTask() {
  if (g_task_count == 0) {
    g_task_count = 1;
  }
  if (g_task_index >= g_task_count) {
    g_task_index = 0;
  }
  return g_tasks[g_task_index];
}

TaskData& taskAt(uint8_t index) {
  if (index >= kMaxTasks) {
    return g_tasks[0];
  }
  return g_tasks[index];
}

void drawCenteredText(const char* line1, const char* line2 = nullptr) {
  M5.Display.fillScreen(kBlack);
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setTextSize(2);
  M5.Display.setCursor(54, 200);
  M5.Display.print(line1);
  if (line2 != nullptr) {
    M5.Display.setTextSize(1);
    M5.Display.setCursor(54, 232);
    M5.Display.print(line2);
  }
}

void drawCenteredTextAt(int center_x, int baseline_y, const char* text, uint8_t text_size,
                        uint16_t text_color) {
  const int width = static_cast<int>(strlen(text)) * 6 * text_size;
  M5.Display.setTextSize(text_size);
  M5.Display.setTextColor(text_color, kBlack);
  M5.Display.setCursor(center_x - width / 2, baseline_y);
  M5.Display.print(text);
}

void printValueOrDash(int value, const char* suffix) {
  if (value < 0) {
    M5.Display.print("--");
  } else {
    M5.Display.print(value);
  }
  M5.Display.print(suffix);
}

int barWidthForPercent(int percent, int max_width) {
  if (percent < 0) {
    return 0;
  }
  return (max_width * clampPercent(percent)) / 100;
}

void drawProgressBar(int x, int y, int width, int height, int percent, uint16_t accent) {
  const uint16_t track = color(31, 31, 70);
  M5.Display.fillRoundRect(x, y, width, height, height / 2, track);
  const int active_width = barWidthForPercent(percent, width);
  if (active_width > 0) {
    M5.Display.fillRoundRect(x, y, active_width, height, height / 2, accent);
  }
}

void drawTopPanelStatic(int arc_center_x, int label_center_x, const char* label, uint16_t accent,
                        int start_deg, int end_deg) {
  M5.Display.drawArc(arc_center_x, 118, 45, 49, 205, 335, color(30, 34, 69));
  M5.Display.drawArc(arc_center_x, 118, 45, 49, start_deg, end_deg, accent);
  M5.Display.fillCircle(label_center_x - 45, 148, 5, accent);
  drawCenteredTextAt(label_center_x, 150, label, 2, kWhite);
}

void drawTopPanelValues() {
  const uint16_t blue = color(89, 177, 255);
  const uint16_t cyan = color(89, 219, 255);

  M5.Display.fillRect(18, 174, 136, 38, kBlack);
  drawCenteredTextAt(kLeftPanelTextCenterX, 174, g_usage.model, 2, kWhite);
  drawCenteredTextAt(kLeftPanelTextCenterX, 196, g_usage.mode, 2, blue);

  M5.Display.fillRect(330, 174, 112, 38, kBlack);
  drawCenteredTextAt(kRightPanelCenterX, 174, g_usage.effort, 2, cyan);
  drawCenteredTextAt(kRightPanelCenterX, 196, "reasoning", 1, kWhite);
}

void drawUsageRow(int y, const char* label, int used_percent, uint16_t accent) {
  M5.Display.fillRect(kMetricLabelX - 6, y - 2, 352, 22, kBlack);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setCursor(kMetricLabelX, y);
  M5.Display.print(label);
  M5.Display.setCursor(kMetricValueX, y);
  printValueOrDash(used_percent, "% used");
  drawProgressBar(kMetricBarX, y + 4, kMetricBarWidth, 12, used_percent, accent);
  M5.Display.setTextColor(accent, kBlack);
  M5.Display.setCursor(kMetricPercentX, y);
  printValueOrDash(used_percent, "%");
}

void drawActivityRow(int y, const char* label, int minutes, int percent, uint16_t accent) {
  M5.Display.fillRect(kMetricLabelX - 6, y - 2, 352, 22, kBlack);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setCursor(kMetricLabelX, y);
  M5.Display.print(label);
  M5.Display.setCursor(kMetricValueX, y);
  if (minutes < 0) {
    M5.Display.print("-- min");
  } else {
    M5.Display.print(minutes);
    M5.Display.print(" min");
  }
  drawProgressBar(kMetricBarX, y + 4, kMetricBarWidth, 12, percent, accent);
  M5.Display.setTextColor(accent, kBlack);
  M5.Display.setCursor(kMetricPercentX, y);
  printValueOrDash(percent, "%");
}

int readStableBatteryPercent(uint32_t now) {
  if (g_displayed_battery_percent >= 0 &&
      static_cast<int32_t>(now - g_next_battery_sample_ms) < 0) {
    return g_displayed_battery_percent;
  }

  g_next_battery_sample_ms = now + kBatterySampleIntervalMs;
  const int raw = M5.Power.getBatteryLevel();
  if (raw < 0 || raw > 100) {
    return g_displayed_battery_percent >= 0 ? g_displayed_battery_percent : 0;
  }
  if (g_displayed_battery_percent < 0) {
    g_displayed_battery_percent = raw;
    return g_displayed_battery_percent;
  }

  const int delta = raw - g_displayed_battery_percent;
  if (abs(delta) > kBatteryNoisePercent) {
    g_displayed_battery_percent += delta > 0 ? kBatteryNoisePercent : -kBatteryNoisePercent;
  }
  return g_displayed_battery_percent;
}

void drawFooterStatus(uint32_t now) {
  const uint16_t battery_color = color(211, 191, 229);
  const int battery = readStableBatteryPercent(now);

  M5.Display.fillRect(96, 402, 260, 30, kBlack);
  M5.Display.setFont(&fonts::efontCN_12);
  M5.Display.setTextSize(1);
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setCursor(kFooterClockX, kFooterY + 4);
  M5.Display.print(g_usage.clock);

  M5.Display.drawRoundRect(kFooterBatteryX, kFooterY + 5, 19, 10, 2, battery_color);
  M5.Display.fillRect(kFooterBatteryX + 19, kFooterY + 8, 3, 4, battery_color);
  const int fill_width = (15 * battery) / 100;
  if (fill_width > 0) {
    M5.Display.fillRect(kFooterBatteryX + 2, kFooterY + 7, fill_width, 6, battery_color);
  }
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setCursor(kFooterBatteryX + 28, kFooterY + 4);
  M5.Display.print(battery);
  M5.Display.print("%");
  M5.Display.setFont(&fonts::Font0);
  g_next_footer_refresh_ms = now + kFooterRefreshIntervalMs;
}

void drawPageIndicator() {
  const int active_page = static_cast<int>(g_current_page);
  const int start_x = kScreenCenter - 10;
  for (int index = 0; index < kPageCount; ++index) {
    const uint16_t indicator_color = index == active_page ? color(91, 177, 255) : color(51, 56, 78);
    M5.Display.fillCircle(start_x + index * 20, 444, index == active_page ? 4 : 3,
                          indicator_color);
  }
}

int sliderWidthForValue(uint8_t value, uint8_t min_value, uint8_t max_value) {
  if (max_value <= min_value) {
    return 0;
  }
  const uint8_t clamped = clampByte(value, min_value, max_value);
  return (kSettingsSliderWidth * (clamped - min_value)) / (max_value - min_value);
}

uint8_t valueFromSliderX(int x, uint8_t min_value, uint8_t max_value) {
  if (x < kSettingsSliderX) {
    x = kSettingsSliderX;
  }
  const int slider_end = kSettingsSliderX + kSettingsSliderWidth;
  if (x > slider_end) {
    x = slider_end;
  }
  const int range = max_value - min_value;
  return static_cast<uint8_t>(min_value + ((x - kSettingsSliderX) * range +
                                           kSettingsSliderWidth / 2) /
                                              kSettingsSliderWidth);
}

int percentForSetting(uint8_t value, uint8_t min_value, uint8_t max_value) {
  if (max_value <= min_value) {
    return 0;
  }
  const uint8_t clamped = clampByte(value, min_value, max_value);
  return ((clamped - min_value) * 100) / (max_value - min_value);
}

uint32_t currentScreenTimeoutMs() {
  if (g_settings.screen_timeout_index >=
      sizeof(kScreenTimeoutOptionsMs) / sizeof(kScreenTimeoutOptionsMs[0])) {
    return kScreenTimeoutOptionsMs[kDefaultScreenTimeoutIndex];
  }
  return kScreenTimeoutOptionsMs[g_settings.screen_timeout_index];
}

void markUserActivity(uint32_t now) {
  g_last_interaction_ms = now;
}

void applySettings() {
  if (!g_screen_dimmed) {
    M5.Display.setBrightness(g_settings.brightness);
  }
  M5.Speaker.setVolume(g_settings.volume);
}

void saveSettings() {
  g_preferences.putUChar("brightness", g_settings.brightness);
  g_preferences.putUChar("volume", g_settings.volume);
  g_preferences.putUChar("screenTimeout", g_settings.screen_timeout_index);
  g_settings_save_pending = false;
  g_settings_last_save_ms = millis();
}

uint8_t screenTimeoutIndexFromTouchX(int x) {
  if (x <= kSettingsOptionX) {
    return 0;
  }
  for (uint8_t index = 0; index <= kScreenTimeoutNeverIndex; ++index) {
    const int left = kSettingsOptionX + index * (kSettingsOptionWidth + kSettingsOptionGap);
    const int right = left + kSettingsOptionWidth;
    if (x >= left && x <= right) {
      return index;
    }
    if (index < kScreenTimeoutNeverIndex && x < right + kSettingsOptionGap) {
      return index;
    }
  }
  return kScreenTimeoutNeverIndex;
}

void drawSettingsSlider(const char* label, int y, uint8_t value, uint8_t min_value,
                        uint8_t max_value, uint16_t accent) {
  const uint16_t track = color(31, 35, 55);
  const uint16_t muted = color(151, 162, 188);
  const int active_width = sliderWidthForValue(value, min_value, max_value);
  const int percent = percentForSetting(value, min_value, max_value);

  M5.Display.setFont(&fonts::efontCN_16_b);
  M5.Display.setTextSize(1);
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setCursor(82, y - 48);
  M5.Display.print(label);
  M5.Display.setFont(&fonts::Font0);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(muted, kBlack);
  M5.Display.setCursor(326, y - 48);
  M5.Display.print(percent);
  M5.Display.print("%");

  M5.Display.fillRoundRect(kSettingsSliderX, y, kSettingsSliderWidth, 14, 7, track);
  if (active_width > 0) {
    M5.Display.fillRoundRect(kSettingsSliderX, y, active_width, 14, 7, accent);
  }
  M5.Display.fillCircle(kSettingsSliderX + active_width, y + 7, 13, accent);
  M5.Display.drawCircle(kSettingsSliderX + active_width, y + 7, 16, color(81, 91, 132));
}

void drawScreenTimeoutOptions() {
  const uint16_t accent = color(255, 188, 84);
  const uint16_t muted = color(151, 162, 188);
  const uint16_t option_bg = color(29, 34, 51);
  const uint16_t option_border = color(65, 73, 101);
  const int option_top = kSettingsTimeoutY - 8;

  M5.Display.setFont(&fonts::efontCN_16_b);
  M5.Display.setTextSize(1);
  M5.Display.setTextColor(kWhite, kBlack);
  M5.Display.setCursor(82, kSettingsTimeoutY - 48);
  M5.Display.print("息屏");

  M5.Display.setFont(&fonts::efontCN_12);
  M5.Display.setTextSize(1);
  for (uint8_t index = 0; index <= kScreenTimeoutNeverIndex; ++index) {
    const int x = kSettingsOptionX + index * (kSettingsOptionWidth + kSettingsOptionGap);
    const bool selected = index == g_settings.screen_timeout_index;
    M5.Display.fillRoundRect(x, option_top, kSettingsOptionWidth, kSettingsOptionHeight, 8,
                             selected ? accent : option_bg);
    M5.Display.drawRoundRect(x, option_top, kSettingsOptionWidth, kSettingsOptionHeight, 8,
                             selected ? accent : option_border);
    M5.Display.setTextColor(selected ? kBlack : muted, selected ? accent : option_bg);
    M5.Display.setCursor(x + 10, option_top + 9);
    M5.Display.print(kScreenTimeoutLabels[index]);
  }
  M5.Display.setFont(&fonts::Font0);
}

void drawSettingsPage() {
  if (!g_settings.dirty) {
    return;
  }

  const uint16_t blue = color(91, 177, 255);
  const uint16_t cyan = color(89, 219, 255);
  const uint16_t green = color(58, 215, 125);
  const uint16_t card = color(15, 19, 30);
  const uint16_t card_border = color(51, 58, 82);

  M5.Display.fillScreen(kBlack);
  M5.Display.drawCircle(kScreenCenter, kScreenCenter, 218, color(16, 22, 35));
  M5.Display.drawArc(kScreenCenter, kScreenCenter, 205, 208, 205, 300, color(18, 39, 77));
  M5.Display.drawArc(kScreenCenter, kScreenCenter, 205, 208, 20, 95, color(42, 27, 82));

  M5.Display.setFont(&fonts::Font0);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(blue, kBlack);
  M5.Display.setCursor(142, 52);
  M5.Display.print("SETTINGS");

  M5.Display.setTextSize(1);
  M5.Display.setTextColor(color(164, 174, 204), kBlack);
  M5.Display.setCursor(158, 84);
  M5.Display.print("A+B EXIT");

  M5.Display.fillRoundRect(54, 108, 358, 284, 18, card);
  M5.Display.drawRoundRect(54, 108, 358, 284, 18, card_border);
  drawSettingsSlider("亮度", kSettingsBrightnessY, g_settings.brightness, kMinBrightness,
                     kMaxBrightness, cyan);
  drawSettingsSlider("音量", kSettingsVolumeY, g_settings.volume, 0, 255, green);
  drawScreenTimeoutOptions();

  M5.Display.setFont(&fonts::Font0);
  g_settings.dirty = false;
}

void markSettingsChanged() {
  applySettings();
  g_settings.dirty = true;
  g_settings_save_pending = true;
  drawSettingsPage();
  const uint32_t now = millis();
  if (static_cast<int32_t>(now - g_settings_last_save_ms) >=
      static_cast<int32_t>(kSettingsSaveIntervalMs)) {
    saveSettings();
  }
}

void handleSettingsTouch() {
  if (M5.Touch.getCount() == 0) {
    return;
  }
  const auto touch = M5.Touch.getDetail();
  if (!touch.isPressed() && !touch.isDragging()) {
    return;
  }
  markUserActivity(millis());

  if (abs(touch.y - kSettingsBrightnessY) <= kSettingsSliderHitRadius) {
    const uint8_t brightness = valueFromSliderX(touch.x, kMinBrightness, kMaxBrightness);
    if (brightness != g_settings.brightness) {
      g_settings.brightness = brightness;
      markSettingsChanged();
    }
    return;
  }

  if (abs(touch.y - kSettingsVolumeY) <= kSettingsSliderHitRadius) {
    const uint8_t volume = valueFromSliderX(touch.x, 0, 255);
    if (volume != g_settings.volume) {
      g_settings.volume = volume;
      markSettingsChanged();
    }
    return;
  }

  if (abs(touch.y - kSettingsTimeoutY) <= kSettingsSliderHitRadius) {
    const uint8_t timeout_index = screenTimeoutIndexFromTouchX(touch.x);
    if (timeout_index != g_settings.screen_timeout_index) {
      g_settings.screen_timeout_index = timeout_index;
      markSettingsChanged();
    }
  }
}

void drawTaskPetFrame(void);

void drawTaskTitle(const TaskData& task, uint16_t card) {
  M5.Display.setFont(&fonts::efontCN_16_b);
  M5.Display.setTextSize(1);
  M5.Display.setTextColor(kWhite, card);
  M5.Display.setClipRect(78, 102, 286, 30);
  M5.Display.setCursor(78, 108);
  M5.Display.print(task.title);
  M5.Display.clearClipRect();
}

void drawTaskStatusPage(uint32_t now, bool force = false) {
  const bool footer_due = static_cast<int32_t>(now - g_next_footer_refresh_ms) >= 0;
  const bool full_redraw = force || g_page_dirty || g_usage.dirty;
  if (!full_redraw) {
    if (footer_due) {
      drawFooterStatus(now);
      drawPageIndicator();
    }
    return;
  }

  const uint16_t blue = color(91, 177, 255);
  const uint16_t cyan = color(89, 219, 255);
  const uint16_t green = color(58, 215, 125);
  const uint16_t red = color(255, 84, 65);
  const uint16_t card = color(18, 22, 31);
  const uint16_t card_border = color(58, 63, 76);
  const uint16_t muted = color(160, 168, 190);
  const TaskData& task = currentTask();
  const bool running = strcmp(task.status, "RUNNING") == 0;

  M5.Display.fillScreen(kBlack);
  M5.Display.drawCircle(kScreenCenter, kScreenCenter, 218, color(16, 22, 35));
  M5.Display.drawArc(kScreenCenter, kScreenCenter, 205, 208, 198, 286, color(24, 49, 94));
  M5.Display.drawArc(kScreenCenter, kScreenCenter, 205, 208, 20, 95, color(42, 27, 82));

  M5.Display.setFont(&fonts::Font0);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(blue, kBlack);
  M5.Display.setCursor(118, 42);
  M5.Display.print("TASK STATUS");

  M5.Display.fillRoundRect(54, 82, 358, 178, 18, card);
  M5.Display.drawRoundRect(54, 82, 358, 178, 18, card_border);
  M5.Display.fillCircle(378, 112, 13, running ? green : red);
  M5.Display.setTextColor(kBlack, running ? green : red);
  M5.Display.setCursor(374, 104);
  M5.Display.print(running ? ">" : "!");

  drawTaskTitle(task, card);

  M5.Display.setFont(&fonts::Font0);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(running ? green : muted, card);
  M5.Display.setCursor(78, 142);
  M5.Display.print(task.status);
  M5.Display.setTextSize(1);
  M5.Display.setTextColor(cyan, card);
  M5.Display.setCursor(250, 148);
  M5.Display.print("updated ");
  M5.Display.print(task.age);
  M5.Display.setTextColor(muted, card);
  M5.Display.setCursor(348, 148);
  M5.Display.print(g_task_index + 1);
  M5.Display.print("/");
  M5.Display.print(g_task_count);

  M5.Display.setFont(&fonts::efontCN_14);
  M5.Display.setTextSize(1);
  M5.Display.setTextColor(kWhite, card);
  M5.Display.setClipRect(78, 176, 306, 60);
  M5.Display.setTextWrap(true, true);
  M5.Display.setCursor(78, 176);
  M5.Display.print(task.body);
  M5.Display.setTextWrap(false, false);
  M5.Display.clearClipRect();

  drawTaskPetFrame();
  drawFooterStatus(now);
  drawPageIndicator();
  M5.Display.setFont(&fonts::Font0);
  g_page_dirty = false;
  g_usage.dirty = false;
}

void drawTaskPetFrame() {
  M5.Display.pushImage(kTaskPetX, kTaskPetY, kFrameWidth, kFrameHeight, g_frame);
}

void drawHeaderStatus() {
  const uint16_t status = g_usage.synced ? color(78, 216, 255) : color(255, 84, 65);
  M5.Display.fillRect(174, 60, 118, 11, kBlack);
  M5.Display.drawLine(176, 65, 290, 65, color(76, 159, 255));
  M5.Display.fillCircle(kScreenCenter, 65, 2, status);
}

void drawDashboardDynamics(uint32_t now, bool force = false) {
  if (g_usage.synced && static_cast<uint32_t>(now - g_usage.last_sync_ms) > kSyncTimeoutMs) {
    g_usage.synced = false;
    g_usage.dirty = true;
  }
  const bool footer_due =
      static_cast<int32_t>(now - g_next_footer_refresh_ms) >= 0;
  if (!force && !g_usage.dirty && !footer_due) {
    return;
  }
  if (!force && !g_usage.dirty) {
    drawFooterStatus(now);
    return;
  }

  const uint16_t red = color(255, 84, 65);
  const uint16_t blue = color(84, 155, 255);
  const uint16_t cyan = color(87, 232, 232);
  const uint16_t guide = color(42, 53, 92);

  drawHeaderStatus();
  drawTopPanelValues();

  M5.Display.fillRect(kMetricLabelX - 6, 222, 176, 25, kBlack);
  M5.Display.setTextSize(2);
  M5.Display.setTextColor(red, kBlack);
  M5.Display.setCursor(kMetricLabelX, 226);
  M5.Display.print("Live Metrics");
  M5.Display.fillCircle(215, 233, 4, g_usage.synced ? cyan : red);
  M5.Display.drawLine(kMetricBarX, 246, kMetricBarX + kMetricBarWidth, 246, guide);

  drawUsageRow(258, g_usage.primary_label, g_usage.primary_used_percent, red);
  drawUsageRow(286, g_usage.secondary_label, g_usage.secondary_used_percent, blue);

  drawCenteredTextAt(kScreenCenter, 326, "Activity", 2, kWhite);
  M5.Display.drawLine(kMetricBarX, 334, kMetricBarX + kMetricBarWidth, 334, guide);

  drawActivityRow(354, "DAY", g_usage.day_minutes, g_usage.day_percent, red);
  drawActivityRow(382, "WK", g_usage.week_minutes, g_usage.week_percent, blue);
  drawFooterStatus(now);
  g_usage.dirty = false;
}

void drawDashboardStatic() {
  const uint16_t blue = color(96, 181, 255);
  const uint16_t cyan = color(89, 219, 255);
  const uint16_t violet = color(126, 93, 255);
  const uint16_t red = color(255, 84, 65);
  const uint16_t ring = color(16, 22, 35);

  M5.Display.fillScreen(kBlack);
  M5.Display.drawCircle(kScreenCenter, kScreenCenter, 218, ring);
  M5.Display.drawCircle(kScreenCenter, kScreenCenter, 219, color(5, 8, 15));
  M5.Display.drawArc(kScreenCenter, kScreenCenter, 205, 208, 205, 300, color(18, 39, 77));
  M5.Display.drawArc(kScreenCenter, kScreenCenter, 205, 208, 25, 112, color(42, 27, 82));

  M5.Display.setTextSize(3);
  M5.Display.setTextColor(blue, kBlack);
  M5.Display.setCursor(187, 32);
  M5.Display.print("CodeX");

  drawTopPanelStatic(kLeftPanelArcCenterX, kLeftPanelTextCenterX, "MODEL", red, 218, 284);
  drawTopPanelStatic(kRightPanelArcCenterX, kRightPanelCenterX, "EFFORT", cyan, 238, 316);

  M5.Display.drawCircle(kScreenCenter, 148, 78, color(17, 24, 51));
  M5.Display.drawArc(kScreenCenter, 148, 86, 89, 144, 224, violet);
  M5.Display.drawArc(kScreenCenter, 148, 86, 89, 314, 360, blue);
  M5.Display.drawArc(kScreenCenter, 148, 86, 89, 0, 40, blue);

  M5.Display.setTextSize(2);
  M5.Display.setTextColor(red, kBlack);
  M5.Display.setCursor(kMetricLabelX, 226);
  M5.Display.print("Live Metrics");
  drawCenteredTextAt(kScreenCenter, 326, "Activity", 2, kWhite);

  M5.Display.drawLine(kMetricBarX, 246, kMetricBarX + kMetricBarWidth, 246,
                      color(42, 53, 92));
  M5.Display.drawLine(kMetricBarX, 334, kMetricBarX + kMetricBarWidth, 334,
                      color(42, 53, 92));
  drawPageIndicator();
  g_dashboard_ready = true;
  drawDashboardDynamics(millis(), true);
}

bool readFrameFile(const char* state_name, uint8_t frame_index) {
  char path[64];
  snprintf(path, sizeof(path), "/pet/%s_%02u.rgb565", state_name, frame_index);

  File file = LittleFS.open(path, "r");
  if (!file) {
    Serial.printf("missing frame: %s\n", path);
    drawCenteredText("Missing frame", path);
    return false;
  }

  if (file.size() != kFrameBytes) {
    Serial.printf("bad frame size: %s size=%u expected=%u\n", path,
                  static_cast<unsigned>(file.size()), static_cast<unsigned>(kFrameBytes));
    drawCenteredText("Bad frame size", path);
    file.close();
    return false;
  }

  const size_t read_bytes = file.read(reinterpret_cast<uint8_t*>(g_frame), kFrameBytes);
  file.close();
  if (read_bytes != kFrameBytes) {
    Serial.printf("short read: %s read=%u expected=%u\n", path,
                  static_cast<unsigned>(read_bytes), static_cast<unsigned>(kFrameBytes));
    drawCenteredText("Short frame read", path);
    return false;
  }
  return true;
}

void drawFrame() {
  if (g_settings_active) {
    drawSettingsPage();
    return;
  }

  const AnimationState& state = kStates[g_state_index];
  if (!readFrameFile(state.name, g_frame_index)) {
    g_ready = false;
    return;
  }

  const uint32_t now = millis();
  if (g_current_page == ScreenPage::kDashboard) {
    if (!g_dashboard_ready) {
      drawDashboardStatic();
    }
    drawDashboardDynamics(now);
    M5.Display.pushImage(kPetX, kPetY, kFrameWidth, kFrameHeight, g_frame);
    return;
  }

  if (g_current_page == ScreenPage::kTaskStatus) {
    drawTaskStatusPage(now);
    drawTaskPetFrame();
  }
}

bool wakeScreenFromTouch(uint32_t now) {
  if (!g_screen_dimmed || M5.Touch.getCount() == 0) {
    return false;
  }

  const auto touch = M5.Touch.getDetail();
  if (!touch.isPressed() && !touch.isDragging() && !touch.wasFlicked()) {
    return false;
  }

  g_screen_dimmed = false;
  markUserActivity(now);
  M5.Display.setBrightness(g_settings.brightness);
  g_dashboard_ready = false;
  g_page_dirty = true;
  g_usage.dirty = true;
  g_settings.dirty = true;
  g_next_frame_ms = now + kStates[g_state_index].durations_ms[g_frame_index];
  drawFrame();
  Serial.println("screen=wake_touch");
  return true;
}

void handleScreenTimeout(uint32_t now) {
  if (g_screen_dimmed || M5.Touch.getCount() > 0 || M5.BtnA.isPressed() || M5.BtnB.isPressed()) {
    return;
  }

  const uint32_t timeout_ms = currentScreenTimeoutMs();
  if (timeout_ms == 0) {
    return;
  }

  if (static_cast<int32_t>(now - g_last_interaction_ms) >= static_cast<int32_t>(timeout_ms)) {
    g_screen_dimmed = true;
    M5.Display.setBrightness(0);
    Serial.println("screen=dim");
  }
}

void toggleSettingsMode() {
  g_settings_active = !g_settings_active;
  if (!g_settings_active && g_settings_save_pending) {
    saveSettings();
  }
  markUserActivity(millis());
  g_dashboard_ready = false;
  g_page_dirty = true;
  g_usage.dirty = true;
  g_settings.dirty = true;
  drawFrame();
  Serial.printf("settings=%s brightness=%u volume=%u screenTimeout=%s\n",
                g_settings_active ? "on" : "off",
                static_cast<unsigned>(g_settings.brightness),
                static_cast<unsigned>(g_settings.volume),
                kScreenTimeoutLabels[g_settings.screen_timeout_index]);
}

void handleSettingsButtonCombo(uint32_t now) {
  const bool both_pressed = M5.BtnA.isPressed() && M5.BtnB.isPressed();
  if (both_pressed) {
    if (!g_settings_combo_latched &&
        static_cast<int32_t>(now - g_settings_last_toggle_ms) >=
            static_cast<int32_t>(kSettingsToggleDebounceMs)) {
      toggleSettingsMode();
      g_settings_combo_latched = true;
      g_settings_ignore_single_buttons = true;
      g_settings_last_toggle_ms = now;
    }
    return;
  }

  if (g_settings_combo_latched && !M5.BtnA.isPressed() && !M5.BtnB.isPressed()) {
    g_settings_combo_latched = false;
  }
  if (g_settings_ignore_single_buttons && !M5.BtnA.isPressed() && !M5.BtnB.isPressed() &&
      !M5.BtnA.wasClicked() && !M5.BtnB.wasClicked()) {
    g_settings_ignore_single_buttons = false;
  }
}

void switchPage(int direction) {
  const int current = static_cast<int>(g_current_page);
  const int next = (current + direction + kPageCount) % kPageCount;
  if (next == current) {
    return;
  }
  markUserActivity(millis());
  g_current_page = static_cast<ScreenPage>(next);
  g_dashboard_ready = false;
  g_page_dirty = true;
  g_usage.dirty = true;
  drawFrame();
  Serial.printf("page=%d\n", next);
}

void switchTask(int direction) {
  if (g_current_page != ScreenPage::kTaskStatus || g_task_count < 2) {
    return;
  }
  const int current = static_cast<int>(g_task_index);
  const int next = current + direction;
  if (next < 0 || next >= static_cast<int>(g_task_count)) {
    return;
  }
  markUserActivity(millis());
  g_task_index = static_cast<uint8_t>(next);
  g_page_dirty = true;
  drawFrame();
  Serial.printf("task=%u/%u\n", static_cast<unsigned>(g_task_index + 1),
                static_cast<unsigned>(g_task_count));
}

void handleTouchNavigation() {
  if (M5.Touch.getCount() == 0) {
    return;
  }
  const auto touch = M5.Touch.getDetail();
  if (!touch.wasFlicked()) {
    return;
  }
  const int dx = touch.distanceX();
  const int dy = touch.distanceY();
  if (abs(dx) >= kSwipeThresholdX && abs(dx) >= abs(dy) * 2) {
    switchPage(dx < 0 ? 1 : -1);
    return;
  }
  if (g_current_page == ScreenPage::kTaskStatus && abs(dy) >= kSwipeThresholdY &&
      abs(dy) >= abs(dx) * 2) {
    switchTask(dy < 0 ? 1 : -1);
  }
}

bool applyTaskField(uint8_t index, const char* field, const char* value) {
  TaskData& task = taskAt(index);
  if (strcmp(field, "Title") == 0) {
    if (isValidTextValue(value, sizeof(task.title))) {
      copyValue(task.title, sizeof(task.title), value);
      return true;
    }
  } else if (strcmp(field, "Status") == 0) {
    if (isValidTokenValue(value, sizeof(task.status) - 1)) {
      copyValue(task.status, sizeof(task.status), value);
      return true;
    }
  } else if (strcmp(field, "Body") == 0) {
    if (isValidTextValue(value, sizeof(task.body))) {
      copyValue(task.body, sizeof(task.body), value);
      return true;
    }
  } else if (strcmp(field, "Age") == 0) {
    if (isValidTokenValue(value, sizeof(task.age) - 1)) {
      copyValue(task.age, sizeof(task.age), value);
      return true;
    }
  }
  return false;
}

bool applyIndexedTaskField(const char* key, const char* value) {
  if (strncmp(key, "task", 4) != 0 || key[4] < '0' || key[4] > '3') {
    return false;
  }
  const uint8_t index = static_cast<uint8_t>(key[4] - '0');
  if (index >= kMaxTasks) {
    return false;
  }
  const char* field = key + 5;
  if (!applyTaskField(index, field, value)) {
    rejectUsageField(key, value);
  }
  return true;
}

void applyUsageField(const char* key, const char* value) {
  if (strcmp(key, "model") == 0) {
    if (isValidModelValue(value)) {
      copyValue(g_usage.model, sizeof(g_usage.model), value);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "effort") == 0) {
    if (isValidEffortValue(value)) {
      copyValue(g_usage.effort, sizeof(g_usage.effort), value);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "mode") == 0) {
    if (isValidTokenValue(value, sizeof(g_usage.mode) - 1)) {
      copyValue(g_usage.mode, sizeof(g_usage.mode), value);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "pLabel") == 0) {
    if (isValidTokenValue(value, sizeof(g_usage.primary_label) - 1)) {
      copyValue(g_usage.primary_label, sizeof(g_usage.primary_label), value);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "sLabel") == 0) {
    if (isValidTokenValue(value, sizeof(g_usage.secondary_label) - 1)) {
      copyValue(g_usage.secondary_label, sizeof(g_usage.secondary_label), value);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "clock") == 0) {
    if (isValidClockText(value)) {
      copyValue(g_usage.clock, sizeof(g_usage.clock), value);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "clockTs") == 0) {
    long parsed_epoch_raw = 0;
    const bool parsed = parseStrictInteger(value, &parsed_epoch_raw);
    const time_t parsed_epoch = static_cast<time_t>(parsed_epoch_raw);
    if (parsed && isValidClockEpoch(parsed_epoch)) {
      g_usage.clock_epoch = parsed_epoch;
      g_usage.clock_sync_ms = millis();
      g_usage.clock_synced = isValidClockEpoch(g_usage.clock_epoch);
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "tzMin") == 0) {
    long parsed_offset_raw = 0;
    const bool parsed = parseStrictInteger(value, &parsed_offset_raw);
    const int parsed_offset = static_cast<int>(parsed_offset_raw);
    if (parsed && isValidTimezoneOffsetMinutes(parsed_offset)) {
      g_usage.timezone_offset_minutes = parsed_offset;
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "taskCount") == 0) {
    int parsed_count = parseInteger(value, 1);
    if (parsed_count < 1) {
      parsed_count = 1;
    }
    if (parsed_count > kMaxTasks) {
      parsed_count = kMaxTasks;
    }
    g_task_count = static_cast<uint8_t>(parsed_count);
    if (g_task_index >= g_task_count) {
      g_task_index = g_task_count - 1;
    }
  } else if (applyIndexedTaskField(key, value)) {
    return;
  } else if (strcmp(key, "taskTitle") == 0) {
    if (applyTaskField(0, "Title", value)) {
      return;
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "taskStatus") == 0) {
    if (applyTaskField(0, "Status", value)) {
      return;
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "taskBody") == 0) {
    if (applyTaskField(0, "Body", value)) {
      return;
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "taskAge") == 0) {
    if (applyTaskField(0, "Age", value)) {
      return;
    } else {
      rejectUsageField(key, value);
    }
  } else if (strcmp(key, "pUsed") == 0) {
    g_usage.primary_used_percent = clampPercent(parseInteger(value, -1));
  } else if (strcmp(key, "sUsed") == 0) {
    g_usage.secondary_used_percent = clampPercent(parseInteger(value, -1));
  } else if (strcmp(key, "dayMin") == 0) {
    g_usage.day_minutes = max(0, parseInteger(value, 0));
  } else if (strcmp(key, "weekMin") == 0) {
    g_usage.week_minutes = max(0, parseInteger(value, 0));
  } else if (strcmp(key, "dayPct") == 0) {
    g_usage.day_percent = clampPercent(parseInteger(value, -1));
  } else if (strcmp(key, "weekPct") == 0) {
    g_usage.week_percent = clampPercent(parseInteger(value, -1));
  }
}

void applyUsageFields(char* payload) {
  char* save_ptr = nullptr;
  char* token = strtok_r(payload, "|", &save_ptr);
  while (token != nullptr) {
    char* equal = strchr(token, '=');
    if (equal != nullptr) {
      *equal = '\0';
      applyUsageField(token, equal + 1);
    }
    token = strtok_r(nullptr, "|", &save_ptr);
  }
}

void markUsageSynced() {
  g_usage.synced = true;
  g_usage.dirty = true;
  g_usage.last_sync_ms = millis();
  Serial.printf("sync=ok model=%s effort=%s %s=%d %s=%d\n", g_usage.model, g_usage.effort,
                g_usage.primary_label, g_usage.primary_used_percent, g_usage.secondary_label,
                g_usage.secondary_used_percent);
}

void applyUsagePacket(char* payload) {
  applyUsageFields(payload);
  markUsageSynced();
}

void resetBlePacket() {
  g_ble_packet[0] = '\0';
  g_ble_packet_length = 0;
  g_ble_packet_active = false;
}

bool appendBleField(const char* payload) {
  if (payload == nullptr || *payload == '\0' || strchr(payload, '=') == nullptr ||
      strchr(payload, '|') != nullptr) {
    return false;
  }
  if (!g_ble_packet_active || strncmp(payload, "model=", 6) == 0) {
    resetBlePacket();
  }
  g_ble_packet_active = true;

  const size_t payload_length = strlen(payload);
  const size_t separator_length = g_ble_packet_length == 0 ? 0 : 1;
  if (g_ble_packet_length + separator_length + payload_length >= sizeof(g_ble_packet)) {
    resetBlePacket();
    return false;
  }
  if (separator_length > 0) {
    g_ble_packet[g_ble_packet_length++] = '|';
  }
  memcpy(g_ble_packet + g_ble_packet_length, payload, payload_length);
  g_ble_packet_length += payload_length;
  g_ble_packet[g_ble_packet_length] = '\0';
  return true;
}

void processBleLine() {
  if (strncmp(g_ble_line, "CUX|", 4) != 0) {
    resetBlePacket();
    Serial.println("ble=bad_payload");
    return;
  }

  char* payload = g_ble_line + 4;
  if (strcmp(payload, "commit=1") == 0) {
    if (g_ble_packet_active && g_ble_packet_length > 0) {
      applyUsagePacket(g_ble_packet);
      resetBlePacket();
      Serial.println("ble=commit_ok");
    } else {
      markUsageSynced();
      Serial.println("ble=sync_ok");
    }
    return;
  }

  if (strchr(payload, '|') != nullptr) {
    resetBlePacket();
    applyUsagePacket(payload);
    Serial.println("ble=packet_ok");
    return;
  }

  if (appendBleField(payload)) {
    Serial.println("ble=field_ok");
  } else {
    resetBlePacket();
    Serial.println("ble=bad_field");
  }
}

void processBleBytes(const uint8_t* bytes, size_t length) {
  for (size_t index = 0; index < length; ++index) {
    const char c = static_cast<char>(bytes[index]);
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      g_ble_line[g_ble_line_length] = '\0';
      processBleLine();
      g_ble_line_length = 0;
      continue;
    }
    if (g_ble_line_length < sizeof(g_ble_line) - 1) {
      g_ble_line[g_ble_line_length++] = c;
    } else {
      g_ble_line_length = 0;
      Serial.println("ble=line_overflow");
    }
  }
}

class UsageBleCallbacks : public BLECharacteristicCallbacks {
 public:
  void onWrite(BLECharacteristic* characteristic) override {
    std::string value = characteristic->getValue();
    if (value.empty()) {
      return;
    }
    processBleBytes(reinterpret_cast<const uint8_t*>(value.data()), value.length());
  }
};

class UsageServerCallbacks : public BLEServerCallbacks {
 public:
  void onConnect(BLEServer* server) override {
    (void)server;
    Serial.println("ble=client_connected");
  }

  void onDisconnect(BLEServer* server) override {
    (void)server;
    Serial.println("ble=client_disconnected");
    BLEDevice::startAdvertising();
  }
};

UsageBleCallbacks g_ble_callbacks;
UsageServerCallbacks g_server_callbacks;

void setupBleSync() {
  BLEDevice::init(kBleDeviceName);
  BLEServer* server = BLEDevice::createServer();
  server->setCallbacks(&g_server_callbacks);
  BLEService* service = server->createService(kBleServiceUuid);
  BLECharacteristic* characteristic = service->createCharacteristic(
      kBleCharacteristicUuid,
      BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  characteristic->setCallbacks(&g_ble_callbacks);
  characteristic->addDescriptor(new BLE2902());
  service->start();

  BLEAdvertising* advertising = BLEDevice::getAdvertising();
  advertising->addServiceUUID(kBleServiceUuid);
  advertising->setScanResponse(true);
  advertising->setMinPreferred(0x06);
  advertising->setMinPreferred(0x12);
  BLEDevice::startAdvertising();
  Serial.println("ble=advertising name=Codex StopWatch");
}

void applyWifiField(const char* key, const char* value) {
  if (strcmp(key, "ssid") == 0) {
    copyValue(g_wifi.ssid, sizeof(g_wifi.ssid), value);
  } else if (strcmp(key, "pass") == 0) {
    copyValue(g_wifi.password, sizeof(g_wifi.password), value);
  } else if (strcmp(key, "url") == 0) {
    copyValue(g_wifi.url, sizeof(g_wifi.url), value);
  }
}

void startWifiConnect(uint32_t now) {
  if (!g_wifi.configured) {
    return;
  }
  WiFi.mode(WIFI_STA);
  WiFi.begin(g_wifi.ssid, g_wifi.password);
  g_wifi.next_reconnect_ms = now + kWifiReconnectIntervalMs;
  Serial.println("wifi=connecting");
}

void saveWifiConfig() {
  g_preferences.putString("ssid", g_wifi.ssid);
  g_preferences.putString("pass", g_wifi.password);
  g_preferences.putString("url", g_wifi.url);
  g_wifi.configured = strlen(g_wifi.ssid) > 0 && strlen(g_wifi.url) > 0;
  g_wifi.next_fetch_ms = 0;
  startWifiConnect(millis());
}

void applyWifiPacket(char* payload) {
  char* save_ptr = nullptr;
  char* token = strtok_r(payload, "|", &save_ptr);
  while (token != nullptr) {
    char* equal = strchr(token, '=');
    if (equal != nullptr) {
      *equal = '\0';
      applyWifiField(token, equal + 1);
    }
    token = strtok_r(nullptr, "|", &save_ptr);
  }
  saveWifiConfig();
  Serial.println("wifi=configured");
}

void processSerialLine() {
  if (strncmp(g_serial_line, "CUX|", 4) == 0) {
    applyUsagePacket(g_serial_line + 4);
  } else if (strncmp(g_serial_line, "WIFI|", 5) == 0) {
    applyWifiPacket(g_serial_line + 5);
  }
}

void loadWifiConfig() {
  g_preferences.begin("codexpet", false);
  String ssid = g_preferences.getString("ssid", "");
  String password = g_preferences.getString("pass", "");
  String url = g_preferences.getString("url", "");
  ssid.toCharArray(g_wifi.ssid, sizeof(g_wifi.ssid));
  password.toCharArray(g_wifi.password, sizeof(g_wifi.password));
  url.toCharArray(g_wifi.url, sizeof(g_wifi.url));
  g_wifi.configured = strlen(g_wifi.ssid) > 0 && strlen(g_wifi.url) > 0;
  if (g_wifi.configured) {
    startWifiConnect(millis());
  }
}

void loadSettings() {
  g_settings.brightness = clampByte(g_preferences.getUChar("brightness", kDefaultBrightness),
                                    kMinBrightness, kMaxBrightness);
  g_settings.volume = clampByte(g_preferences.getUChar("volume", kDefaultVolume), 0, 255);
  g_settings.screen_timeout_index =
      clampByte(g_preferences.getUChar("screenTimeout", kDefaultScreenTimeoutIndex), 0,
                kScreenTimeoutNeverIndex);
  g_settings.dirty = true;
  g_settings_save_pending = false;
}

void fetchUsageOverHttp(uint32_t now) {
  if (!g_wifi.configured || WiFi.status() != WL_CONNECTED ||
      static_cast<int32_t>(now - g_wifi.next_fetch_ms) < 0) {
    return;
  }
  g_wifi.next_fetch_ms = now + kWifiFetchIntervalMs;

  HTTPClient http;
  http.setTimeout(1500);
  if (!http.begin(g_wifi.url)) {
    Serial.println("wifi=http_begin_failed");
    return;
  }
  const int code = http.GET();
  if (code == HTTP_CODE_OK) {
    String body = http.getString();
    body.trim();
    if (body.startsWith("CUX|")) {
      char packet[kLineBufferSize];
      body.toCharArray(packet, sizeof(packet));
      applyUsagePacket(packet + 4);
      Serial.println("wifi=sync_ok");
    } else {
      Serial.println("wifi=bad_payload");
    }
  } else {
    Serial.printf("wifi=http_code %d\n", code);
  }
  http.end();
}

void handleWifi(uint32_t now) {
  if (!g_wifi.configured) {
    return;
  }
  if (WiFi.status() != WL_CONNECTED) {
    if (static_cast<int32_t>(now - g_wifi.next_reconnect_ms) >= 0) {
      startWifiConnect(now);
    }
    return;
  }
  fetchUsageOverHttp(now);
}

void processSerialInput() {
  while (Serial.available() > 0) {
    const char c = static_cast<char>(Serial.read());
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      g_serial_line[g_serial_line_length] = '\0';
      processSerialLine();
      g_serial_line_length = 0;
      continue;
    }
    if (g_serial_line_length < sizeof(g_serial_line) - 1) {
      g_serial_line[g_serial_line_length++] = c;
    } else {
      g_serial_line_length = 0;
    }
  }
}

void nextState() {
  markUserActivity(millis());
  g_state_index = (g_state_index + 1) % kStateCount;
  g_frame_index = 0;
  drawFrame();
  g_next_frame_ms = millis() + kStates[g_state_index].durations_ms[g_frame_index];
  Serial.printf("state=%s\n", kStates[g_state_index].name);
}

void togglePause() {
  markUserActivity(millis());
  g_paused = !g_paused;
  drawFrame();
  Serial.printf("paused=%s\n", g_paused ? "true" : "false");
}

void logHeartbeat(uint32_t now) {
  if (static_cast<int32_t>(now - g_next_log_ms) < 0) {
    return;
  }
  g_next_log_ms = now + 2000;
  Serial.printf("heartbeat ready=%s state=%s frame=%u paused=%s sync=%s\n",
                g_ready ? "true" : "false", kStates[g_state_index].name,
                static_cast<unsigned>(g_frame_index), g_paused ? "true" : "false",
                g_usage.synced ? "on" : "off");
}

void setupDisplay() {
  auto cfg = M5.config();
  M5.begin(cfg);
  M5.Display.setBrightness(kDefaultBrightness);
  M5.Display.setColorDepth(16);
  // LittleFS 里的帧读入 uint16_t 后是正常 RGB565；LovyanGFX 需要显式开启源字节序匹配。
  M5.Display.setSwapBytes(true);
  M5.Display.fillScreen(kBlack);
}

bool setupStorage() {
  if (LittleFS.begin(false, "/littlefs", 10, kLittleFsPartitionLabel)) {
    Serial.printf("LittleFS mounted: total=%u used=%u label=%s\n",
                  static_cast<unsigned>(LittleFS.totalBytes()),
                  static_cast<unsigned>(LittleFS.usedBytes()), kLittleFsPartitionLabel);
    return true;
  }
  Serial.println("LittleFS mount failed");
  drawCenteredText("LittleFS failed", "partition label: littlefs");
  return false;
}

bool setupFrameBuffer() {
  g_frame = static_cast<uint16_t*>(
      heap_caps_malloc(kFrameBytes, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT));
  if (g_frame == nullptr) {
    g_frame = static_cast<uint16_t*>(malloc(kFrameBytes));
  }
  if (g_frame == nullptr) {
    Serial.println("frame buffer allocation failed");
    drawCenteredText("No frame buffer", "PSRAM allocation failed");
    return false;
  }
  return true;
}

}  // namespace

void setup() {
  Serial.begin(115200);
  delay(300);
  setupDisplay();
  Serial.println("Codex realtime dashboard pet viewer for M5Stack StopWatch");

  if (!setupFrameBuffer() || !setupStorage()) {
    g_ready = false;
    return;
  }
  loadWifiConfig();
  loadSettings();
  applySettings();
  setupBleSync();
  copyValue(g_usage.clock, sizeof(g_usage.clock), "--月--日 -- --:--:--");

  g_ready = true;
  g_last_interaction_ms = millis();
  drawFrame();
  g_next_frame_ms = millis() + kStates[g_state_index].durations_ms[g_frame_index];
  g_next_log_ms = millis() + 2000;
}

void loop() {
  M5.update();
  processSerialInput();
  const uint32_t now = millis();
  if (wakeScreenFromTouch(now)) {
    delay(10);
    return;
  }
  if (g_screen_dimmed) {
    handleWifi(now);
    delay(50);
    return;
  }

  handleSettingsButtonCombo(now);
  if (M5.Touch.getCount() > 0 || M5.BtnA.isPressed() || M5.BtnB.isPressed()) {
    markUserActivity(now);
  }

  if (g_settings_active) {
    handleWifi(now);
    handleSettingsTouch();
    if (g_settings_save_pending &&
        static_cast<int32_t>(now - g_settings_last_save_ms) >=
            static_cast<int32_t>(kSettingsSaveIntervalMs)) {
      saveSettings();
    }
    drawSettingsPage();
    handleScreenTimeout(now);
    delay(10);
    return;
  }

  handleTouchNavigation();

  if (!g_settings_ignore_single_buttons && M5.BtnA.wasClicked()) {
    nextState();
  }
  if (!g_settings_ignore_single_buttons && M5.BtnB.wasClicked()) {
    togglePause();
  }

  if (!g_ready || g_paused) {
    handleScreenTimeout(now);
    delay(10);
    return;
  }

  handleWifi(now);
  logHeartbeat(now);
  if (static_cast<int32_t>(now - g_next_frame_ms) >= 0) {
    const AnimationState& state = kStates[g_state_index];
    g_frame_index = (g_frame_index + 1) % state.frame_count;
    drawFrame();
    g_next_frame_ms = now + state.durations_ms[g_frame_index];
  } else {
    if (g_current_page == ScreenPage::kDashboard) {
      drawDashboardDynamics(now);
    } else {
      drawTaskStatusPage(now);
    }
  }

  handleScreenTimeout(now);
  delay(2);
}
