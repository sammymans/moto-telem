#pragma once
#include <Arduino.h>
#include <cassert>
#include <vector>

using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_ERR_TIMEOUT = 1, ESP_FAIL = 2;
inline const char *esp_err_to_name(int e) { return e == ESP_OK ? "ESP_OK" : "MOCK_ERROR"; }
constexpr int GPIO_NUM_21 = 21, GPIO_NUM_22 = 22;
// Match the installed ESP-IDF legacy driver values, including real 0x2/0x600 logs.
constexpr int TWAI_MODE_NORMAL = 0, TWAI_MODE_LISTEN_ONLY = 2;
constexpr uint32_t TWAI_ALERT_TX_IDLE = 0x1, TWAI_ALERT_TX_SUCCESS = 0x2,
    TWAI_ALERT_ARB_LOST = 0x80, TWAI_ALERT_BUS_ERROR = 0x200,
    TWAI_ALERT_TX_FAILED = 0x400, TWAI_ALERT_RX_QUEUE_FULL = 0x800,
    TWAI_ALERT_BUS_OFF = 0x2000;
#define pdMS_TO_TICKS(ms) (ms)
struct twai_message_t {
  uint32_t identifier = 0;
  unsigned extd = 0, rtr = 0, ss = 0, self = 0;
  uint8_t data_length_code = 0, data[8] = {};
};
struct twai_general_config_t { int mode; int tx_queue_len = 0, rx_queue_len = 0; uint32_t alerts_enabled = 0; };
struct twai_timing_config_t { int bitrate; };
struct twai_filter_config_t { bool all; };
#define TWAI_GENERAL_CONFIG_DEFAULT(tx, rx, mode) twai_general_config_t{mode}
#define TWAI_TIMING_CONFIG_500KBITS() twai_timing_config_t{500000}
#define TWAI_FILTER_CONFIG_ACCEPT_ALL() twai_filter_config_t{true}
struct twai_status_info_t {
  uint32_t tx_error_counter = 0, rx_error_counter = 0, tx_failed_count = 0,
      bus_error_count = 0, arb_lost_count = 0, rx_missed_count = 0;
};
inline bool installed = false, running = false, alertRead = false, rxDelivered = false;
inline int mode = -1, activeInstalls = 0;
inline uint32_t configuredAlerts = TWAI_ALERT_TX_SUCCESS;
inline int affectedCase = 1;
inline bool emitRx = false, extendedRx = false, failSubmit = false, failReceive = false,
    failStatus = false, failStop = false, failUninstall = false,
    failInstall = false, failStart = false, counterError = false;
inline std::vector<twai_message_t> sent;
inline std::vector<uint32_t> sendTimes;
inline int twai_driver_install(const twai_general_config_t *g, const twai_timing_config_t *t,
                               const twai_filter_config_t *f) {
  assert(!installed && t->bitrate == 500000 && f->all && g->tx_queue_len == 0);
  assert(g->rx_queue_len == 64);
  assert(g->alerts_enabled == (g->mode == TWAI_MODE_NORMAL ?
      TWAI_ALERT_TX_SUCCESS | TWAI_ALERT_TX_FAILED | TWAI_ALERT_BUS_ERROR |
      TWAI_ALERT_BUS_OFF | TWAI_ALERT_ARB_LOST | TWAI_ALERT_RX_QUEUE_FULL : 0));
  if (g->mode == TWAI_MODE_NORMAL && failInstall) return ESP_FAIL;
  installed = true; mode = g->mode; alertRead = rxDelivered = false;
  if (mode == TWAI_MODE_NORMAL) ++activeInstalls;
  return ESP_OK;
}
inline int twai_start() {
  assert(installed);
  if (mode == TWAI_MODE_NORMAL && failStart) return ESP_FAIL;
  running = true; return ESP_OK;
}
inline int twai_stop() {
  running = false;
  return mode == TWAI_MODE_NORMAL && failStop ? ESP_FAIL : ESP_OK;
}
inline int twai_driver_uninstall() {
  installed = false;
  return mode == TWAI_MODE_NORMAL && failUninstall ? ESP_FAIL : ESP_OK;
}
inline int twai_transmit(const twai_message_t *m, int timeout) {
  assert(installed && running && mode == TWAI_MODE_NORMAL && timeout == 0);
  sent.push_back(*m); sendTimes.push_back(clockMs);
  return failSubmit ? ESP_FAIL : ESP_OK;
}
inline int twai_read_alerts(uint32_t *alerts, int) {
  if (alertRead) return ESP_ERR_TIMEOUT;
  alertRead = true;
  *alerts = activeInstalls == affectedCase ? configuredAlerts : TWAI_ALERT_TX_SUCCESS;
  return ESP_OK;
}
inline int twai_receive(twai_message_t *m, int timeout) {
  assert(installed && running);
  clockMs += timeout;
  if (mode == TWAI_MODE_NORMAL && activeInstalls == affectedCase) {
    if (failReceive) return ESP_FAIL;
    if (emitRx && !rxDelivered) {
      rxDelivered = true;
      m->identifier = extendedRx ? 0x18FF1234 : 0x456;  // Unrelated RX must be printed too.
      m->extd = extendedRx;
      m->data_length_code = 2; m->data[0] = 0xAB; m->data[1] = 0xCD;
      return ESP_OK;
    }
  }
  return ESP_ERR_TIMEOUT;
}
inline int twai_get_status_info(twai_status_info_t *s) {
  *s = {};
  if (mode == TWAI_MODE_NORMAL && counterError) s->bus_error_count = 1;
  return mode == TWAI_MODE_NORMAL && failStatus ? ESP_FAIL : ESP_OK;
}
