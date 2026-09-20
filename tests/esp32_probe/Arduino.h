#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdio>
#include <cstdarg>
#include <deque>
#include <string>

inline uint32_t clockMs = 0;
inline uint32_t millis() { return clockMs; }
inline void delay(uint32_t ms) { clockMs += ms; }
struct MockSerial {
  std::string output;
  std::deque<char> input;
  void begin(int) {}
  int available() { return input.size(); }
  char read() { char c = input.front(); input.pop_front(); return c; }
  void print(const char *s) { output += s; }
  void println(const char *s = "") { output += std::string(s) + "\n"; }
  void printf(const char *format, ...) {
    char buffer[1024];
    va_list args;
    va_start(args, format);
    std::vsnprintf(buffer, sizeof(buffer), format, args);
    va_end(args);
    output += buffer;
  }
};
inline MockSerial Serial;
