// Field listener + bounded OBD suite. Original ESP32 + MCP2562FD.
// TX GPIO21, RX GPIO22. Boots LISTEN ONLY; 'p' runs one suite per boot.
#include <Arduino.h>
#include "driver/twai.h"

bool used = false;
bool listening = false;
uint32_t received = 0;
uint32_t lastStatus = 0;

struct ObdProbe {
  uint32_t id;
  bool extended;
  uint8_t pid;
  const char *name;
};

// Service 01 only. These addresses are candidates, not verified Yamaha targets.
const ObdProbe probes[] = {
  {0x7DF, false, 0x00, "Functional supported PIDs (ACK baseline)"},
  {0x7DF, false, 0x0C, "Functional RPM"},
  {0x7DF, false, 0x0D, "Functional speed"},
  {0x7DF, false, 0x05, "Functional coolant"},
  {0x7DF, false, 0x11, "Functional throttle"},
  {0x7E0, false, 0x00, "Physical supported PIDs"},
  {0x7E0, false, 0x0C, "Physical RPM"},
  {0x18DB33F1, true, 0x00, "29-bit functional supported PIDs"},
  {0x18DB33F1, true, 0x0C, "29-bit functional RPM"},
  {0x18DA10F1, true, 0x00, "29-bit physical supported PIDs"},
  {0x18DA10F1, true, 0x0C, "29-bit physical RPM"},
};
constexpr size_t probeCount = sizeof(probes) / sizeof(probes[0]);
constexpr uint32_t receiveWindowMs = 2000;
constexpr uint32_t caseGapMs = 500;
constexpr uint32_t stopAlerts = TWAI_ALERT_TX_FAILED | TWAI_ALERT_BUS_ERROR |
    TWAI_ALERT_BUS_OFF | TWAI_ALERT_ARB_LOST | TWAI_ALERT_RX_QUEUE_FULL;
// Explicit declaration keeps Arduino's generated prototypes after the type.
bool runProbe(const ObdProbe &probe);

void printFrame(const twai_message_t &frame) {
  Serial.printf("RX ID=0x%03lX %s DLC=%u", (unsigned long)frame.identifier,
                frame.extd ? "EXT" : "STD", frame.data_length_code);
  if (frame.rtr) {
    Serial.print(" RTR");
  } else {
    Serial.print(" DATA=");
    for (int i = 0; i < frame.data_length_code && i < 8; ++i) {
      Serial.printf("%s%02X", i ? " " : "", frame.data[i]);
    }
  }
  Serial.println();
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  twai_general_config_t general = TWAI_GENERAL_CONFIG_DEFAULT(
      GPIO_NUM_21, GPIO_NUM_22, TWAI_MODE_LISTEN_ONLY);
  general.tx_queue_len = 0;
  general.rx_queue_len = 64;
  twai_timing_config_t timing = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t filter = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  esp_err_t result = twai_driver_install(&general, &timing, &filter);
  if (result == ESP_OK) {
    result = twai_start();
    if (result != ESP_OK) twai_driver_uninstall();
  }
  if (result != ESP_OK) {
    used = true;  // Require reset after failed initialization.
    Serial.printf("Listener initialization failed: %s; reset to retry.\n", esp_err_to_name(result));
    return;
  }
  listening = true;
  lastStatus = millis();
  Serial.println("LISTEN ONLY READY: 500 kbit/s. No data, ACK, or error frames transmitted.");
  Serial.printf("OBD SUITE v2: enter p for up to %u read-only requests at 500 kbit/s (~30 seconds).\n", (unsigned)probeCount);
  Serial.println("ESP32-only test: disconnect SH-C31G from CAN; ignition ON, engine OFF.");
  Serial.println("If using the optional SH-C31G observer, it must be LISTEN ONLY before p. First listening test: leave p alone.");
}

bool runProbe(const ObdProbe &probe) {
  twai_general_config_t general = TWAI_GENERAL_CONFIG_DEFAULT(
      GPIO_NUM_21, GPIO_NUM_22, TWAI_MODE_NORMAL);
  general.tx_queue_len = 0;
  general.rx_queue_len = 64;
  general.alerts_enabled = TWAI_ALERT_TX_SUCCESS | stopAlerts;
  twai_timing_config_t timing = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t filter = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  esp_err_t result = twai_driver_install(&general, &timing, &filter);
  if (result != ESP_OK) {
    Serial.printf("Install failed: %s\n", esp_err_to_name(result));
    return false;
  }
  result = twai_start();
  if (result != ESP_OK) {
    Serial.printf("Start failed: %s\n", esp_err_to_name(result));
    twai_driver_uninstall();
    return false;
  }

  twai_message_t request = {};
  request.identifier = probe.id;
  request.extd = probe.extended;
  request.data_length_code = 8;
  request.ss = 1;  // No automatic retry after an error or arbitration loss.
  request.data[0] = 2;
  request.data[1] = 1;
  request.data[2] = probe.pid;
  // Zero padding; no self reception and no no-ACK mode.
  uint32_t started = millis();
  result = twai_transmit(&request, 0);
  uint32_t observed = 0;
  uint32_t rxCount = 0;
  bool receiveFailed = false;
  if (result != ESP_OK) {
    Serial.printf("Submission failed: %s\n", esp_err_to_name(result));
  } else {
    Serial.printf("Submitted once: 0x%lX %s 02 01 %02X 00 00 00 00 00; awaiting hardware result.\n",
                  (unsigned long)probe.id, probe.extended ? "EXT" : "STD", probe.pid);
    while (millis() - started < receiveWindowMs) {
      uint32_t alerts = 0;
      if (twai_read_alerts(&alerts, 0) == ESP_OK) {
        observed |= alerts;
      }
      if (observed & stopAlerts) break;
      twai_message_t rx = {};
      esp_err_t rxResult = twai_receive(&rx, pdMS_TO_TICKS(10));
      if (rxResult == ESP_OK) {
        ++rxCount;
        printFrame(rx);
      } else if (rxResult != ESP_ERR_TIMEOUT) {
        Serial.printf("Receive failed: %s\n", esp_err_to_name(rxResult));
        receiveFailed = true;
        break;
      }
    }
    uint32_t alerts = 0;
    if (twai_read_alerts(&alerts, 0) == ESP_OK) observed |= alerts;
  }
  twai_status_info_t status = {};
  esp_err_t statusResult = twai_get_status_info(&status);
  // Stop before printing the result; no pending transmission left running.
  esp_err_t stopResult = twai_stop();
  esp_err_t uninstallResult = twai_driver_uninstall();
  if (observed & TWAI_ALERT_TX_SUCCESS) {
    Serial.println("TX_SUCCESS: another CAN node acknowledged the frame. This is not an OBD reply.");
  } else if (observed & TWAI_ALERT_TX_FAILED) {
    Serial.println("TX_FAILED: single attempt failed; missing ACK, bus error, or arbitration loss may be responsible.");
  } else if (result == ESP_OK) {
    Serial.println("TX_UNCONFIRMED: no completion result within 2 seconds; not proof of reception.");
  }
  Serial.printf("Alerts=0x%lX RX=%lu\n", (unsigned long)observed, (unsigned long)rxCount);
  if (observed & TWAI_ALERT_BUS_ERROR) Serial.println("BUS_ERROR (not necessarily an ACK error)");
  if (observed & TWAI_ALERT_ARB_LOST) Serial.println("ARBITRATION_LOST");
  if (observed & TWAI_ALERT_BUS_OFF) Serial.println("BUS_OFF");
  if (observed & TWAI_ALERT_RX_QUEUE_FULL) Serial.println("RX_QUEUE_FULL: some receive frames were lost");
  if (statusResult == ESP_OK) {
    Serial.printf("TEC=%lu REC=%lu TX_failed=%lu bus_errors=%lu arbitration_lost=%lu RX_missed=%lu\n",
                  (unsigned long)status.tx_error_counter, (unsigned long)status.rx_error_counter,
                  (unsigned long)status.tx_failed_count, (unsigned long)status.bus_error_count,
                  (unsigned long)status.arb_lost_count, (unsigned long)status.rx_missed_count);
  } else {
    Serial.printf("Status read failed: %s\n", esp_err_to_name(statusResult));
  }
  Serial.printf("Stop: %s; uninstall: %s.\n",
                esp_err_to_name(stopResult), esp_err_to_name(uninstallResult));
  if (rxCount) {
    Serial.println("RX observed: no further requests will be sent. Inspect the raw frames above.");
  }
  // Advance only after an acknowledged, error-free attempt with no RX.
  return result == ESP_OK && !receiveFailed && rxCount == 0 &&
      (observed & TWAI_ALERT_TX_SUCCESS) && !(observed & stopAlerts) &&
      statusResult == ESP_OK && status.tx_error_counter == 0 &&
      status.rx_error_counter == 0 && status.tx_failed_count == 0 &&
      status.bus_error_count == 0 && status.arb_lost_count == 0 &&
      status.rx_missed_count == 0 && stopResult == ESP_OK && uninstallResult == ESP_OK;
}

void runSuite() {
  Serial.println("Starting OBD suite: one single-shot attempt per case; 00 padding; all RX IDs printed.");
  size_t attempted = 0;
  bool completed = true;
  for (size_t i = 0; i < probeCount; ++i) {
    Serial.printf("\n[%u/%u] %s\n", (unsigned)(i + 1), (unsigned)probeCount, probes[i].name);
    ++attempted;
    if (!runProbe(probes[i])) {
      Serial.println("Suite stopped early: RX, transmission/status error, or unconfirmed transmission. See case output.");
      completed = false;
      break;
    }
    if (i + 1 < probeCount) delay(caseGapMs);  // CAN is stopped between cases.
  }
  if (completed) Serial.println("Suite complete: all requests acknowledged; no RX frames observed.");
  Serial.printf("Cases attempted: %u/%u. Reset board to re-arm.\n", (unsigned)attempted, (unsigned)probeCount);
}

void loop() {
  if (Serial.available()) {
    char command = Serial.read();
    if (command == 'p' && !used) {
      used = true;  // At most one suite per boot, even after failure.
      if (listening) {
        listening = false;
        esp_err_t stopped = twai_stop();
        esp_err_t removed = twai_driver_uninstall();
        if (stopped != ESP_OK || removed != ESP_OK) {
          Serial.printf("Cannot switch modes: stop=%s uninstall=%s; reset required.\n",
                        esp_err_to_name(stopped), esp_err_to_name(removed));
          return;
        }
      }
      runSuite();
    } else if (command == 'p') {
      Serial.println("Suite unavailable; reset board to re-arm in listen-only mode.");
    }
  }
  if (listening) {
    twai_message_t frame = {};
    esp_err_t result = twai_receive(&frame, pdMS_TO_TICKS(10));
    if (result == ESP_OK) {
      ++received;
      printFrame(frame);
    } else if (result != ESP_ERR_TIMEOUT) {
      listening = false;
      used = true;
      twai_stop();
      twai_driver_uninstall();
      Serial.printf("Receive failed: %s; stopped, reset required.\n", esp_err_to_name(result));
    }
    if (listening && millis() - lastStatus >= 2000) {
      lastStatus = millis();
      twai_status_info_t status = {};
      if (twai_get_status_info(&status) == ESP_OK) {
        Serial.printf("LISTEN ONLY: RX=%lu bus_errors=%lu RX_missed=%lu\n",
                      (unsigned long)received, (unsigned long)status.bus_error_count,
                      (unsigned long)status.rx_missed_count);
      }
    }
  } else {
    delay(10);
  }
}
