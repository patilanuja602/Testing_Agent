#pragma once
#include <string>
#include <vector>

namespace cfg {

enum class Status { Ok, ParseError, MissingRequired, OutOfRange, NotInitialised, AlreadyInitialised, IoError, UnknownKey };

struct ParseIssue { int line; std::string message; };

struct Settings {
    int poll_interval_ms = 1000;   // valid 10..60000
    int max_retries = 3;           // valid 0..10
    double scale = 1.0;            // valid >0
    bool verbose = false;
    std::string device_name;       // required
};

#ifdef CFG_STRICT_KEYS
constexpr bool kStrictKeys = true;
#else
constexpr bool kStrictKeys = false;
#endif
}  // namespace cfg
