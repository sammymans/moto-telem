#include <cassert>
#include <string>
#include "../../firmware/esp32_obd_probe/esp32_obd_probe.ino"

int main(int argc, char **argv) {
  assert(argc == 2);
  std::string scenario = argv[1];
  if (scenario == "rx_first") emitRx = true;
  if (scenario == "rx_later") { emitRx = true; affectedCase = 3; }
  if (scenario == "rx_extended") { emitRx = true; extendedRx = true; }
  if (scenario == "tx_failed") configuredAlerts = TWAI_ALERT_TX_FAILED;
  if (scenario == "tx_failed_bus_error") configuredAlerts = TWAI_ALERT_TX_FAILED | TWAI_ALERT_BUS_ERROR;
  if (scenario == "bus_error") configuredAlerts |= TWAI_ALERT_BUS_ERROR;
  if (scenario == "bus_off") configuredAlerts = TWAI_ALERT_BUS_OFF;
  if (scenario == "arbitration") configuredAlerts = TWAI_ALERT_ARB_LOST;
  if (scenario == "overflow") configuredAlerts |= TWAI_ALERT_RX_QUEUE_FULL;
  if (scenario == "unconfirmed") configuredAlerts = 0;
  if (scenario == "idle_only") configuredAlerts = TWAI_ALERT_TX_IDLE;
  if (scenario == "ack_then_unconfirmed") { configuredAlerts = 0; affectedCase = 2; }
  if (scenario == "submit_error") failSubmit = true;
  if (scenario == "receive_error") failReceive = true;
  if (scenario == "status_error") failStatus = true;
  if (scenario == "counter_error") counterError = true;
  if (scenario == "stop_error") failStop = true;
  if (scenario == "uninstall_error") failUninstall = true;
  if (scenario == "install_error") failInstall = true;
  if (scenario == "start_error") failStart = true;

  setup();
  assert(mode == TWAI_MODE_LISTEN_ONLY && sent.empty());
  for (int i = 0; i < 5; ++i) loop();
  assert(sent.empty());
  Serial.input = {'p', '\n', 'p'};
  loop();
  size_t expected = scenario == "silent" ? 11 : scenario == "rx_later" ? 3 :
      scenario == "ack_then_unconfirmed" ? 2 :
      (failInstall || failStart) ? 0 : 1;
  assert(sent.size() == expected);
  assert(!installed && !running && used && !listening);
  assert(clockMs < 31000);  // Includes startup delay and all 11 receive windows.
  loop(); loop();
  assert(sent.size() == expected);  // Queued/repeated p must never run again.
  assert(Serial.output.find("Suite unavailable") != std::string::npos);

  if (scenario == "silent") {
    const uint32_t ids[] = {0x7DF, 0x7DF, 0x7DF, 0x7DF, 0x7DF, 0x7E0, 0x7E0,
                            0x18DB33F1, 0x18DB33F1, 0x18DA10F1, 0x18DA10F1};
    const uint8_t pids[] = {0, 12, 13, 5, 17, 0, 12, 0, 12, 0, 12};
    for (size_t i = 0; i < sent.size(); ++i) {
      const auto &m = sent[i];
      assert(m.identifier == ids[i] && m.extd == (i >= 7));
      assert(m.ss == 1 && m.rtr == 0 && m.self == 0 && m.data_length_code == 8);
      assert(m.data[0] == 2 && m.data[1] == 1 && m.data[2] == pids[i]);
      for (int b = 3; b < 8; ++b) assert(m.data[b] == 0);
      if (i) assert(sendTimes[i] - sendTimes[i-1] >= 2500);
    }
    assert(Serial.output.find("Suite complete: all requests acknowledged; no RX frames observed.") != std::string::npos);
  } else {
    assert(Serial.output.find("Suite stopped early") != std::string::npos);
    assert(Serial.output.find("Suite complete:") == std::string::npos);
    if (emitRx) assert(Serial.output.find(extendedRx ?
        "RX ID=0x18FF1234 EXT DLC=2 DATA=AB CD" :
        "RX ID=0x456 STD DLC=2 DATA=AB CD") != std::string::npos);
    if (scenario == "unconfirmed" || scenario == "idle_only" || scenario == "ack_then_unconfirmed") {
      assert(Serial.output.find("TX_UNCONFIRMED") != std::string::npos);
    }
  }

  // Queuing a frame, reaching TX_IDLE, or receiving failure alerts must never
  // claim acknowledgement. These tests exercise the actual sketch's output.
  if (scenario == "unconfirmed" || scenario == "idle_only" || scenario == "tx_failed" ||
      scenario == "tx_failed_bus_error" || scenario == "submit_error" ||
      scenario == "install_error" || scenario == "start_error") {
    assert(Serial.output.find("TX_SUCCESS:") == std::string::npos);
  }
  if (scenario == "tx_failed_bus_error") {
    assert(Serial.output.find("Alerts=0x600 RX=0") != std::string::npos);
  }
  if (scenario == "ack_then_unconfirmed") {
    auto secondCase = Serial.output.find("[2/11]");
    assert(secondCase != std::string::npos);
    assert(Serial.output.find("TX_SUCCESS:") < secondCase);
    assert(Serial.output.find("TX_SUCCESS:", secondCase) == std::string::npos);
  }
}
