#pragma once
#include <cstdint>
#include <string>

namespace alm {

enum class Priority { Low = 1, Medium = 2, High = 3, Critical = 4 };
enum class AlarmState { Inactive, ActiveUnacked, ActiveAcked, ClearedUnacked };
enum class Result { Ok, NotFound, InvalidTransition, InvalidArgument, Suppressed, CapacityExceeded };

struct Alarm {
    int id = 0;
    std::string tag;
    Priority priority = Priority::Low;
    AlarmState state = AlarmState::Inactive;
    std::uint32_t raised_at = 0;
    std::uint32_t occurrences = 0;
};

const char *to_string(AlarmState s);
bool is_active(AlarmState s);
}  // namespace alm
