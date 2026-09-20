// Bench only: motorcycle disconnected. MCP2562FD TXD -> GPIO21, RXD -> GPIO22.
// Both controllers use normal mode, allowing CAN acknowledgements.
#include <Arduino.h>
#include "driver/twai.h"

bool canReady = false;
// false: receive laptop frames; true: repeat the original 0x123 sender test.
constexpr bool TRANSMIT_TEST_FRAMES = false;

void setup() {
  Serial.begin(115200);
  delay(1000);

  twai_general_config_t general = TWAI_GENERAL_CONFIG_DEFAULT(
      GPIO_NUM_21, GPIO_NUM_22, TWAI_MODE_NORMAL);  // TX, RX
  general.tx_queue_len = 0;  // No backlog if the other device isn't ready.
  twai_timing_config_t timing = TWAI_TIMING_CONFIG_500KBITS();
  twai_filter_config_t filter = TWAI_FILTER_CONFIG_ACCEPT_ALL();

  esp_err_t result = twai_driver_install(&general, &timing, &filter);
  if (result == ESP_OK) {
    result = twai_start();
    if (result != ESP_OK) twai_driver_uninstall();
  }
  if (result != ESP_OK) {
    Serial.printf("CAN initialization failed: %s\n", esp_err_to_name(result));
    return;
  }
  canReady = true;
  Serial.println("CAN ready: 500 kbit/s, TX GPIO21, RX GPIO22.");
  if (TRANSMIT_TEST_FRAMES) {
    Serial.println("Submitting 0x123 once per second. Submission is not proof of reception.");
  } else {
    Serial.println("RECEIVER READY: waiting for laptop CAN frames. No data frames sent.");
  }
}

void loop() {
  if (canReady && !TRANSMIT_TEST_FRAMES) {
    twai_message_t frame = {};
    esp_err_t result = twai_receive(&frame, pdMS_TO_TICKS(1000));
    if (result == ESP_OK) {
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
    } else if (result != ESP_ERR_TIMEOUT) {
      Serial.printf("Receive failed: %s\n", esp_err_to_name(result));
      delay(1000);
    }
    return;
  }
  if (canReady) {
    twai_message_t frame = {};  // Standard 11-bit ID, data frame, no self reception.
    frame.identifier = 0x123;
    frame.data_length_code = 8;
    frame.ss = 1;  // One attempt per interval; no automatic retransmission.
    for (int i = 0; i < 8; ++i) frame.data[i] = i + 1;

    esp_err_t result = twai_transmit(&frame, 0);
    if (result == ESP_OK) {
      Serial.println("Submitted 0x123: 01 02 03 04 05 06 07 08");
    } else {
      Serial.printf("Submission failed: %s\n", esp_err_to_name(result));
    }
  }
  delay(1000);
}
